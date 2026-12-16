# 演示数据公开来源说明

本目录是 `python -m app.demo_seed` 使用的**公开非敏感数据快照**，随仓库提交以保证离线可复现。
手机号、证件号码（身份证/护照/统一社会信用代码/其他）、保单号、档案编号等**全部由脚本合成**，
不采集、不存储任何真实个人的身份证号、手机号、住址或保单信息；公开数据仅用于生成虚构业务演示中的
姓名、地区码与企业简称文本，不对应任何真实客户关系。

| 文件 | 内容 | 数量 | 来源 | 许可证 | 抓取/生成日期 |
| ---- | ---- | ---- | ---- | ------ | ------------- |
| `person_names.txt` | 常见中文姓名（2~4 个汉字，去重后按固定随机种子抽样） | 8,000 | [wainshine/Chinese-Names-Corpus](https://github.com/wainshine/Chinese-Names-Corpus) 中 `Chinese_Names_Corpus/Chinese_Names_Corpus（120W）.txt`（原始 1,144,226 条合法中文姓名，seed=20261217 抽样） | Apache-2.0 | 2026-12-17 |
| `area_codes.txt` | 中国县级行政区划 6 位代码 | 2,978 | [modood/Administrative-divisions-of-China](https://github.com/modood/Administrative-divisions-of-China) 中 `dist/areas.json`（民政部公开行政区划数据） | WTFPL | 2026-12-17 |
| `company_names.txt` | 公开上市公司简称（清洗 `*ST`/`ST`/`XD` 前缀与 `-U/-W/-WD/-UW` 后缀） | 600 | 东方财富公开行情接口 `https://push2.eastmoney.com/api/qt/clist/get`（A 股列表，`fields=f12,f14`）快照 | 公开信息 | 2026-12-17 |
| `sample.ofd` | 可被 easyofd 正常解析的最小 OFD 样例（本项目测试用样例的副本） | 1 | 本项目 `backend/tests/fixtures/sample.ofd` | 本项目自有 | 2026-12-16 |

## 使用约束

- 上述列表仅用于毕业设计系统的本地演示数据生成；不得据此对真实个人或企业作任何事实陈述。
- 合成证件号校验位符合国标算法、手机号使用示例号段，均为随机生成；由于号码空间有限，可能与真实号码偶然相同，但未采集任何真实个人数据，也不对应任何真实个人或主体。
- 如将本系统公开分发，请遵守各来源仓库的许可证条款并保留本说明。
