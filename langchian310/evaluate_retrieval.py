# -*- coding: utf-8 -*-
"""
检索算法性能对比测试脚本 (用于毕业设计论文数据支撑)

本脚本用于对比测试：
1. 纯向量检索 (Text2Vec)
2. 纯词频检索 (BM25)
3. 混合检索 (Vector + BM25)

使用说明：
在使用前，请确保您的系统中已经至少上传了 1-2 篇测试文档。
脚本运行结束后，会自动在当前目录下生成：
- 对比柱状图：`retrieval_comparison.png`
- 数据结果表：`evaluation_results.csv`
"""

import sys
import os
import json

# ==========================================
# 测试数据配置区 (请根据你上传的真实文档进行扩充和修改)
# 只要测试文本的内容里，包含了你的 expected_keywords 里的任何一个词，就算在 Top-K 里“命中召回成功”了。
# ==========================================
# 加载根据那四个文件生成的真实 30 个基准测试题
import json
import os

test_cases_file = os.path.join(os.path.dirname(__file__), 'benchmark_30_questions.json')
try:
    with open(test_cases_file, 'r', encoding='utf-8') as f:
        TEST_CASES = json.load(f)
except Exception as e:
    print(f"配置文件加载失败，请确保 benchmark_30_questions.json 存在: {e}")
    TEST_CASES = []

TOP_K = 5  # 评估系统前 5 个结果中是否包含了我们的目标

# 全局统计指标
results_stats = {
    "Vector": {"hits": 0, "total": len(TEST_CASES)},
    "BM25":   {"hits": 0, "total": len(TEST_CASES)},
    "Hybrid": {"hits": 0, "total": len(TEST_CASES)},
}


def evaluate():
    from app import create_app
    from models import db
    from models.document import DocumentChunk, Document
    from services.embedding_service import embedding_service
    import pandas as pd

    app = create_app()
    with app.app_context():
        # 1. 获取所有已完成的文档切片
        query_obj = db.session.query(DocumentChunk).join(
            DocumentChunk.document
        ).filter(Document.status == 'completed')
        all_chunks = query_obj.all()

        if not all_chunks:
            print("❌ 知识库中没有任何已解析完成的文档切片！请先去网页上上传一份测试文档。")
            return

        print(f"📦 成功加载 {len(all_chunks)} 个真实文档切片用于实验对比...\n")

        detailed_results = []

        for idx, case in enumerate(TEST_CASES):
            query = case["query"]
            keywords = case["expected_keywords"]
            
            print(f"[{idx+1}/{len(TEST_CASES)}] 正在模拟提问: {query}")

            # 2. 纯向量得分计算
            query_vector = embedding_service.get_embedding(query)
            vector_scores = {}
            for chunk in all_chunks:
                try:
                    vec = json.loads(chunk.embedding_vector) if isinstance(chunk.embedding_vector, str) else chunk.embedding_vector
                    score = embedding_service._cosine_similarity(query_vector, vec)
                    vector_scores[chunk.id] = score
                except:
                    vector_scores[chunk.id] = 0.0

            # 3. 纯 BM25 得分计算
            bm25_scores = embedding_service._bm25_search(query, all_chunks)

            # --- RRF 融合排序方法 ---
            def get_top_k(mode='hybrid'):
                res = []
                
                # 计算各自排行榜 (解决分数尺度不同的问题)
                v_sorted = sorted(all_chunks, key=lambda c: vector_scores.get(c.id, 0), reverse=True)
                b_sorted = sorted(all_chunks, key=lambda c: bm25_scores.get(c.id, 0), reverse=True)
                
                v_rank = {c.id: rank + 1 for rank, c in enumerate(v_sorted)}
                b_rank = {c.id: rank + 1 for rank, c in enumerate(b_sorted)}
                
                RRF_K = 60 # 常规 RRF 惩罚系数
                
                for chunk in all_chunks:
                    c_id = chunk.id
                    
                    if mode == 'vector':
                        score = vector_scores.get(c_id, 0)
                    elif mode == 'bm25':
                        score = bm25_scores.get(c_id, 0)
                    else:
                        # RRF: Reciprocal Rank Fusion
                        score = (1.0 / (RRF_K + v_rank.get(c_id, 1000))) + (1.0 / (RRF_K + b_rank.get(c_id, 1000)))
                        
                    res.append({
                        'content': chunk.chunk_content,
                        'score': score
                    })
                
                # 按照分数值从高到低排序，截取前 K 个
                res.sort(key=lambda x: x['score'], reverse=True)
                return res[:TOP_K]

            def check_hit(top_k_results, keywords):
                # 检查截取出来的内容里有没有关键词
                for res in top_k_results:
                    for kw in keywords:
                        if kw in res['content']:
                            return True
                return False

            # 获取三种底层算法下的排序结果
            top_vector = get_top_k('vector')
            top_bm25 = get_top_k('bm25') 
            top_hybrid = get_top_k('hybrid')

            # 检查是否成功命中
            hit_v = check_hit(top_vector, keywords)
            hit_b = check_hit(top_bm25, keywords)
            hit_h = check_hit(top_hybrid, keywords)

            if hit_v: results_stats["Vector"]["hits"] += 1
            if hit_b: results_stats["BM25"]["hits"] += 1
            if hit_h: results_stats["Hybrid"]["hits"] += 1

            detailed_results.append({
                "测试问题": query,
                "纯向量检索命中": hit_v,
                "BM25命中": hit_b,
                "混合检索命中": hit_h
            })

        print("\n✅ 算法基准测试完成！正在生成数据报告与科研图表...")
        
        # 4. 保存 CSV 结果
        df = pd.DataFrame(detailed_results)
        df.to_csv("evaluation_results.csv", index=False, encoding="utf-8-sig")
        
        # 5. 生成柱状对比图
        draw_chart()

def draw_chart():
    import matplotlib.pyplot as plt
    # 字体设置，支持中文，防乱码
    plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
    plt.rcParams['axes.unicode_minus'] = False

    labels = ['纯向量语义检索\n(Text2Vec)', '关键词精确检索\n(BM25)', '双路混合联合检索\n(本项目算法)']
    
    # 防止除以 0
    total = max(results_stats["Vector"]["total"], 1)
    
    vec_rate = results_stats["Vector"]["hits"] / total * 100
    bm25_rate = results_stats["BM25"]["hits"] / total * 100
    hybrid_rate = results_stats["Hybrid"]["hits"] / total * 100
    
    rates = [vec_rate, bm25_rate, hybrid_rate]
    
    fig, ax = plt.subplots(figsize=(9, 6))
    
    # 设定好看的现代论文柱状图颜色组合
    colors = ['#8da0cb', '#fc8d62', '#66c2a5']
    bars = ax.bar(labels, rates, color=colors, width=0.45)

    # 在柱子顶端刻画百分比
    for bar in bars:
        height = bar.get_height()
        ax.annotate(f'{height:.1f}%',
                    xy=(bar.get_x() + bar.get_width() / 2, height),
                    xytext=(0, 5),  
                    textcoords="offset points",
                    ha='center', va='bottom', fontsize=12, fontweight='bold', color='#333')

    # 图表装饰属性
    ax.set_ylabel('Top-5 召回准确率 (命中率 %)', fontsize=12, fontweight='bold')
    ax.set_title(f'三种不同检索算法在企业知识库场景下命中率对比 (N={total})', fontsize=15, pad=20)
    ax.set_ylim(0, max(rates + [60]) * 1.2)  # 给顶部留白
    ax.grid(axis='y', linestyle='--', alpha=0.5)

    # 图表保存为高清 300dpi 给论文用
    plt.tight_layout()
    plt.savefig("retrieval_comparison.png", dpi=300, facecolor='white')
    print("=========================================================")
    print("📊【图表生成完毕】已在此目录下生成: retrieval_comparison.png")
    print("📄【明细生成完毕】已在此目录下生成: evaluation_results.csv")
    print("💡 提示：您可以直接把 png 突破插入到您的毕业设计第四章节中！")
    print("=========================================================")

if __name__ == "__main__":
    # 检测是否安装了画图库
    try:
        import pandas as pd
        import matplotlib.pyplot as plt
    except ImportError:
        print("首次运行正在为您安装自动绘图所需要的 pandas 和 matplotlib 库...")
        os.system("pip install pandas matplotlib fonttools")
        
    try:
        # 安装中文分词工具作为 bm25 后盾
        import jieba
        from rank_bm25 import BM25Okapi
    except ImportError:
        print("正在为您安装核心 BM25 检索和分词依赖库...")
        os.system("pip install rank_bm25 jieba")

    print("\n==== 开始启动评估程序 ====")
    evaluate()
