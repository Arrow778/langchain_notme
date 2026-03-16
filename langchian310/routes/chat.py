"""
对话路由 - 流式对话、会话管理
"""
import json
from flask import Blueprint, request, jsonify, Response, stream_with_context
from flask_login import login_required, current_user
from models import db
from models.document import ChatSession, ChatMessage, ChatFeedback, Document
from services.embedding_service import embedding_service
from services.llm_service import llm_service

chat_bp = Blueprint('chat', __name__)


@chat_bp.route('/completions', methods=['POST'])
@login_required
def chat_completions():
    """
    流式对话接口（SSE）
    """
    data = request.get_json()
    if not data:
        return jsonify({'code': 400, 'message': '请求数据为空'}), 400

    question = data.get('message', '').strip()
    session_id = data.get('session_id')

    if not question:
        return jsonify({'code': 400, 'message': '消息内容不能为空'}), 400

    # 获取或创建会话
    if session_id:
        session = ChatSession.query.filter_by(id=session_id, user_id=current_user.id).first()
        if not session:
            return jsonify({'code': 404, 'message': '会话不存在'}), 404
        # 第一条消息时，更新“新对话”标题为实际问题
        msg_count = ChatMessage.query.filter_by(session_id=session.id).count()
        if msg_count == 0 and session.session_name == '新对话':
            session.session_name = question[:20] + ('...' if len(question) > 20 else '')
            db.session.commit()
    else:
        # 兼容旧逻辑：如果前端没传 session_id，照旧创建
        session_name = question[:20] + ('...' if len(question) > 20 else '')
        session = ChatSession(
            user_id=current_user.id,
            session_name=session_name
        )
        db.session.add(session)
        db.session.commit()

    # 保存用户消息
    user_msg = ChatMessage(
        session_id=session.id,
        role='user',
        content=question
    )
    db.session.add(user_msg)
    db.session.commit()

    # 获取历史消息（用于上下文）
    history_messages = ChatMessage.query.filter_by(session_id=session.id).order_by(
        ChatMessage.created_at.asc()
    ).all()
    chat_history = [{'role': m.role, 'content': m.content} for m in history_messages[:-1]]  # 排除刚加的

    # 搜索相关文档切片
    context_chunks = embedding_service.search_similar_chunks(
        query=question,
        top_k=5,
        user_id=current_user.id
    )

    # 为切片补充文档名称
    source_docs = {}
    for chunk in context_chunks:
        doc_id = chunk.get('document_id')
        if doc_id and doc_id not in source_docs:
            doc = Document.query.get(doc_id)
            if doc:
                source_docs[doc_id] = doc.file_name
        chunk['file_name'] = source_docs.get(doc_id, '未知文档')

    # 构建 RAG 提示词
    messages = llm_service.build_rag_prompt(question, context_chunks, chat_history)

# return  prompt | model | Json2Str
    def generate():
        """SSE 流式生成"""
        full_response = []

        # 首先发送 session_id
        yield f"data: {json.dumps({'type': 'session', 'session_id': session.id})}\n\n"

        for chunk in llm_service.chat_stream(messages):
            full_response.append(chunk)
            yield f"data: {json.dumps({'type': 'content', 'content': chunk})}\n\n"

        # 构建来源信息
        sources = []
        if context_chunks:
            seen = set()
            for chunk in context_chunks:
                doc_name = chunk.get('file_name', '未知文档')
                if doc_name not in seen:
                    seen.add(doc_name)
                    sources.append({
                        'document_id': chunk.get('document_id'),
                        'file_name': doc_name,
                        'similarity': round(chunk.get('similarity', 0), 3)
                    })

        # 保存助手回复
        assistant_content = ''.join(full_response)
        if assistant_content:
            assistant_msg = ChatMessage(
                session_id=session.id,
                role='assistant',
                content=assistant_content,
                sources=sources
            )
            db.session.add(assistant_msg)
            db.session.commit()

        # 发送来源文档信息
        if sources:
            yield f"data: {json.dumps({'type': 'sources', 'sources': sources}, ensure_ascii=False)}\n\n"

        msg_id = assistant_msg.id if assistant_content else None
        yield f"data: {json.dumps({'type': 'done', 'message_id': msg_id})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
            'Connection': 'keep-alive'
        }
    )


@chat_bp.route('/sessions', methods=['GET'])
@login_required
def get_sessions():
    """获取会话列表"""
    sessions = ChatSession.query.filter_by(user_id=current_user.id).order_by(
        ChatSession.updated_at.desc()
    ).all()

    return jsonify({
        'code': 200,
        'data': [s.to_dict() for s in sessions]
    })


@chat_bp.route('/sessions', methods=['POST'])
@login_required
def create_session():
    """创建空会话（新对话）"""
    name = request.args.get('name', '新对话').strip() or '新对话'
    session = ChatSession(
        user_id=current_user.id,
        session_name=name
    )
    db.session.add(session)
    db.session.commit()
    return jsonify({
        'code': 200,
        'data': session.to_dict()
    })


@chat_bp.route('/sessions/<int:session_id>', methods=['GET'])
@login_required
def get_session_detail(session_id):
    """获取会话详情（包含消息）"""
    session = ChatSession.query.filter_by(id=session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'code': 404, 'message': '会话不存在'}), 404

    messages = ChatMessage.query.filter_by(session_id=session.id).order_by(
        ChatMessage.created_at.asc()
    ).all()

    # 批量查询文档是否存在
    all_doc_ids = set()
    for m in messages:
        if m.sources:
            for s in m.sources:
                if s.get('document_id'):
                    all_doc_ids.add(s['document_id'])
    
    valid_docs = set()
    if all_doc_ids:
        # 只查询存在的 ID
        found = Document.query.with_entities(Document.id).filter(Document.id.in_(all_doc_ids)).all()
        valid_docs = {r.id for r in found}

    msg_list = []
    for m in messages:
        item = m.to_dict()
        # 补充反馈信息
        item['feedback'] = m.feedback.rating if m.feedback else None
        
        # 标记已删除的文档
        if item.get('sources'):
            for s in item['sources']:
                did = s.get('document_id')
                if did and did not in valid_docs:
                    s['deleted'] = True
                    #s['file_name'] = f"(已删除) {s.get('file_name','')}" # 前端处理更灵活，或者后端直接处理
        
        msg_list.append(item)

    return jsonify({
        'code': 200,
        'data': {
            **session.to_dict(),
            'messages': msg_list
        }
    })


@chat_bp.route('/sessions/<int:session_id>', methods=['DELETE'])
@login_required
def delete_session(session_id):
    """删除会话"""
    session = ChatSession.query.filter_by(id=session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'code': 404, 'message': '会话不存在'}), 404

    db.session.delete(session)
    db.session.commit()

    return jsonify({'code': 200, 'message': '删除成功'})


@chat_bp.route('/feedback', methods=['POST'])
@login_required
def submit_feedback():
    """提交消息反馈（赞/踩）"""
    data = request.get_json()
    message_id = data.get('message_id')
    rating = data.get('rating')  # 'up' or 'down'
    comment = data.get('comment', '').strip()

    if not message_id or rating not in ('up', 'down'):
        return jsonify({'code': 400, 'message': '参数错误'}), 400

    # 验证消息存在且属于当前用户的会话
    msg = ChatMessage.query.get(message_id)
    if not msg:
        return jsonify({'code': 404, 'message': '消息不存在'}), 404
    session = ChatSession.query.filter_by(id=msg.session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'code': 403, 'message': '无权操作'}), 403

    # 更新或创建反馈
    fb = ChatFeedback.query.filter_by(message_id=message_id).first()
    if fb:
        return jsonify({'code': 400, 'message': '您已经对该消息进行过反馈'}), 400
    else:
        fb = ChatFeedback(message_id=message_id, user_id=current_user.id, rating=rating, comment=comment)
        db.session.add(fb)
    db.session.commit()

    return jsonify({'code': 200, 'data': fb.to_dict()})


@chat_bp.route('/sessions/<int:session_id>/export', methods=['GET'])
@login_required
def export_session(session_id):
    """导出对话记录 (Markdown)"""
    session = ChatSession.query.filter_by(id=session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'code': 404, 'message': '会话不存在'}), 404

    messages = ChatMessage.query.filter_by(session_id=session.id).order_by(
        ChatMessage.created_at.asc()
    ).all()

    # 批量查询文档是否存在
    all_doc_ids = set()
    for msg in messages:
        if msg.sources:
            for s in msg.sources:
                if s.get('document_id'):
                    all_doc_ids.add(s['document_id'])
    
    valid_docs = set()
    if all_doc_ids:
        found = Document.query.with_entities(Document.id).filter(Document.id.in_(all_doc_ids)).all()
        valid_docs = {r.id for r in found}

    # 生成基础文件名 (UTF-8)
    base_name = "".join([c for c in session.session_name if c.isalnum() or c in (' ', '-', '_')]).strip()
    if not base_name:
        base_name = f"session_{session.id}"
    
    # 辅助函数：生成兼容的 Content-Disposition
    from urllib.parse import quote
    def make_header(filename):
        # ASCII fallback (只保留字母数字和特定符号，否则用 ID)
        ascii_name = "".join([c for c in filename if c.isascii() and c.isalnum()])
        if len(ascii_name) < 3:
            ascii_name = f"session_{session.id}_md"
        else:
            # 确保后缀存在
            ext = filename.split('.')[-1]
            if not ascii_name.endswith(ext):
                ascii_name += f".{ext}"
        
        encoded_name = quote(filename)
        return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}'

    # ===== Markdown 导出 =====
    md_content = f"# {session.session_name}\n\n"
    md_content += f"> 导出时间: {session.updated_at.strftime('%Y-%m-%d %H:%M:%S')}\n\n---\n\n"

    for msg in messages:
        role_name = "👤 User" if msg.role == 'user' else "🤖 Assistant"
        md_content += f"### {role_name}\n\n{msg.content}\n\n"
        
        if msg.role == 'assistant' and msg.sources:
            md_content += "**📚 参考来源:**\n"
            for src in msg.sources:
                did = src.get('document_id')
                name = src.get('file_name', '未知文档')
                if did and did not in valid_docs:
                    name = f"(已删除) {name}"
                
                md_content += f"- {name} (相似度: {src.get('similarity', 0)})\n"
            md_content += "\n"
            
        md_content += "---\n\n"

    filename = f"{base_name}.md"
    return Response(
        md_content,
        mimetype='text/markdown',
        headers={
            'Content-Disposition': make_header(filename)
        }
    )
