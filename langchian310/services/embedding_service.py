"""
向量化服务 - 使用 DeepSeek API 进行文本向量化和相似度检索
"""
import json
import httpx
from flask import current_app
from models import db
from models.document import DocumentChunk


class EmbeddingService:
    """向量化服务"""

    def __init__(self):
        """初始化向量模型"""
        self.model = None
        try:
            # 设置 Hugging Face 镜像 (国内加速)
            import os
            from sentence_transformers import SentenceTransformer
            
            # 优先尝试本地模型路径
            # 使用 os.getcwd() 或 __file__ 定位，避免 current_app 上下文错误
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            local_model_path = os.path.join(base_dir, 'local_models', 'text2vec-base-chinese')
            model_name = "shibing624/text2vec-base-chinese"
            
            print(f"正在加载向量模型...")
            try:
                if os.path.exists(local_model_path) and os.path.isdir(local_model_path) and any(os.scandir(local_model_path)):
                    print(f"检测到本地模型，正在加载: {local_model_path}")
                    try:
                        self.model = SentenceTransformer(local_model_path)
                    except TypeError as te:
                        # 这是一个常见错误：用户手动下载时漏掉了 子目录 (1_Pooling)
                        # 我们尝试手动构建模型
                        print(f"标准加载失败 ({te})，尝试手动构建模型布局...")
                        from sentence_transformers import models
                        word_embedding_model = models.Transformer(local_model_path)
                        pooling_model = models.Pooling(word_embedding_model.get_word_embedding_dimension())
                        self.model = SentenceTransformer(modules=[word_embedding_model, pooling_model])
                else:
                    print(f"本地模型未找到，尝试在线加载: {model_name}")
                    self.model = SentenceTransformer(model_name)
                
                print("向量模型加载完成！")
            except Exception as e:
                print(f"向量模型加载失败 (可能是网络原因或文件损坏): {e}")
                print("⚠️  将降级使用 MVP 伪向量模式 (语义搜索精度会下降)")
                self.model = None
        except Exception as e:
            print(f"向量模型库可以未安装或加载失败: {e}")
            print("⚠️  将降级使用 MVP 伪向量模式 (语义搜索精度会下降)")

    def _get_api_config(self):
        """获取 API 配置"""
        return {
            'api_key': current_app.config.get('DEEPSEEK_API_KEY', ''),
            'base_url': current_app.config.get('DEEPSEEK_BASE_URL', 'https://api.deepseek.com'),
        }

    def get_embedding(self, text):
        """
        获取文本的向量表示 (使用 SentenceTransformer)
        """
        if self.model:
            try:
                # encode 返回 numpy array，需要转为 list
                vector = self.model.encode(text)
                return vector.tolist()
            except Exception as e:
                print(f"向量生成失败: {e}")
                return [0.0] * 768 # 降级
        
        # 降级方案：MVP 伪向量 (仅当模型加载失败时使用)
        vector = [0.0] * 768 # 维度调整为 768 以保持兼容性尝试
        for i, char in enumerate(text[:1000]):
            idx = ord(char) % 768
            vector[idx] += 1.0
        
        # 归一化
        norm = sum(v * v for v in vector) ** 0.5
        if norm > 0:
            vector = [v / norm for v in vector]
            
        return vector

    def store_chunk_embeddings(self, document_id, chunks):
        """
        为文档切片生成并存储向量

        Args:
            document_id: 文档ID
            chunks: 切片文本列表

        Returns:
            int: 存储的切片数量
        """
        count = 0
        for idx, chunk_text in enumerate(chunks):
            embedding = self.get_embedding(chunk_text)

            chunk = DocumentChunk(
                document_id=document_id,
                chunk_index=idx,
                chunk_content=chunk_text,
                embedding_vector=json.dumps(embedding)
            )
            db.session.add(chunk)
            count += 1

        db.session.commit()
        return count

    def search_similar_chunks(self, query, top_k=5, user_id=None):
        """
        混合检索：向量检索 + BM25 关键词检索
        """
        # 1. 获取全量切片（生产环境应使用向量数据库）
        from models.document import Document
        query_obj = db.session.query(DocumentChunk).join(
            DocumentChunk.document
        ).filter(Document.status == 'completed')
        all_chunks = query_obj.all()
        
        if not all_chunks:
            return []

        # 2. 向量检索得分
        query_vector = self.get_embedding(query)
        vector_scores = {}
        for chunk in all_chunks:
            try:
                vec = json.loads(chunk.embedding_vector) if isinstance(chunk.embedding_vector, str) else chunk.embedding_vector
                score = self._cosine_similarity(query_vector, vec)
                vector_scores[chunk.id] = score
            except:
                continue

        # 3. BM25 检索得分
        bm25_scores = self._bm25_search(query, all_chunks)

        # 4. 加权融合 (RRF 或 加权求和)
        # 这里使用加权求和: Final = 0.7 * Vector + 0.3 * BM25
        # 注意：BM25 分数通常较大，需要归一化，这里简化处理，仅对 Top 结果融合
        
        final_results = []
        for chunk in all_chunks:
            c_id = chunk.id
            v_score = vector_scores.get(c_id, 0)
            b_score = bm25_scores.get(c_id, 0)
            
            # 简单的归一化假设：Vector [0,1], BM25 [0, ~10+]
            # 我们让 BM25 的影响力限制在一定范围内
            # 混合分数 = 向量分 + (BM25分 * 0.05) -> 让关键词匹配作为加分项
            final_score = v_score + (b_score * 0.05)
            
            # 过滤低分结果
            if final_score < current_app.config.get('SIMILARITY_THRESHOLD', 0.4):
                continue
            
            final_results.append({
                'chunk_id': chunk.id,
                'document_id': chunk.document_id,
                'chunk_index': chunk.chunk_index,
                'content': chunk.chunk_content,
                'similarity': final_score,
                'vector_score': v_score,
                'bm25_score': b_score
            })

        # 5. 排序返回
        final_results.sort(key=lambda x: x['similarity'], reverse=True)
        return final_results[:top_k]

    def _bm25_search(self, query, chunks):
        """
        BM25 关键词检索
        """
        try:
            import jieba
            from rank_bm25 import BM25Okapi
        except ImportError:
            # 如果没安装库，直接返回空分
            return {}

        # 临时构建语料库（生产环境应预先构建并缓存）
        tokenized_corpus = [list(jieba.cut(c.chunk_content)) for c in chunks]
        bm25 = BM25Okapi(tokenized_corpus)
        
        tokenized_query = list(jieba.cut(query))
        doc_scores = bm25.get_scores(tokenized_query)
        
        scores = {}
        for idx, score in enumerate(doc_scores):
            if score > 0:
                scores[chunks[idx].id] = score
        return scores

    @staticmethod
    def _cosine_similarity(vec_a, vec_b):
        """计算余弦相似度"""
        if len(vec_a) != len(vec_b):
            return 0.0

        dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = sum(a * a for a in vec_a) ** 0.5
        norm_b = sum(b * b for b in vec_b) ** 0.5

        if norm_a == 0 or norm_b == 0:
            return 0.0

        return dot_product / (norm_a * norm_b)


# 全局实例
embedding_service = EmbeddingService()
