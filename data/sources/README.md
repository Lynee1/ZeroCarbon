# 参考资料登记

| 文件 | 内容 |
|---|---|
| `register.csv` | 每个网址的编号、存档文件名、SHA-256 校验码、大小、下载日期、状态 |
| `未能存档.csv` | 下载不了的网址和原因 |
| `trace.csv` | 每条参数对应的原文、页码或表号、原文片段、核对结果（程序生成） |
| `review.csv` | 人工核对结论，优先于程序的自动匹配 |
| `changelog.csv` | 参数修改记录：旧值、新值、原因、日期 |
| `资料总表.xlsx` | 给人看的总表：资料名称、网址、DOI、本地文件链接、用途（由 `build_source_index.py` 生成） |
| `titles.csv` | 手工补的资料名称、用途和 DOI |
| `reference_files.csv` | 从合作方提供的参考文件里提取的内容 |
| `extra_urls.txt` | 参考库之外也要存档的网址 |
| `files/` | 原文。有版权，只存本地，不同步到 GitHub |

```bash
pip install pymupdf xlrd                     # 只有核对原文时才需要
python scripts/archive_sources.py            # 下载还没有存档的网址
python scripts/archive_sources.py --check    # 检查存档是否被改过或丢失
python scripts/trace_sources.py              # 重新核对
python scripts/build_source_index.py         # 重新生成资料总表
```

修改参考库的数值后：在 `changelog.csv` 加一行，重新运行核对，再看过原文并更新 `review.csv`。
