# tou_periods.csv: sources and conventions

Accessed 2026-12-12. `hour` h means the interval [h:00, h+1:00). Periods: sharp / peak / flat / valley.
A row whose `province` has no suffix (e.g. `jiangsu`) is the default profile for that province. Rows with a suffix
(`province:season`) are seasonal variants. Deep-valley (深谷) hours are mapped to `valley`; their extra discount sits in prices_costs.csv.

## Jiangsu (default = summer/winter base)
- Source: 苏发改价格发〔2025〕426号, effective 2025-06-01: https://fzggw.jiangsu.gov.cn/art/2025/4/30/art_284_11557001.html .
  The hours also appear in footnote 3 of the State Grid Jiangsu agency-purchase tariff notices for 2026-01 and 2026-04:
  http://www.js.sgcc.com.cn/images/xxgk/gwntgdgs/djhsfbz/2026/03/30/1488128839461908480.pdf
- Summer/winter (Jun-Aug, Dec-Feb): peak 14-22; flat 6-11, 13-14, 22-24; valley 0-6, 11-13.
- Spring/autumn (Mar-May, Sep-Nov): peak 15-22; flat 6-10, 14-15, 22-02; valley 2-6, 10-14.
- Sharp hours (industrial users ≥315 kVA only): Jul-Aug 14:00-15:00 and 19:30-21:30; Dec-Jan 18:00-20:00.
  The data is hourly, so 19:30-21:30 is shown as hour 20 sharp, with hours 19 and 21 left as peak (both are half-sharp).
- Deep valley (深谷, 10-14h) applies only on the Spring Festival, May Day and National Day holidays.
- Caveat: since 2026-03-01, Jiangsu no longer sets administrative time-of-use (TOU) hours for users who trade directly in the market. These hours apply to users whose power is bought through the grid company's agency purchase (代理购电) and to retail packages.

## Shandong (default = Mar-Jun)
- Source: 鲁发改价格函〔2026〕68号, effective 2026-10-01, reported in https://sd.dzwww.com/sdnews/202609/t20260911_18105205.htm .
  The same hours appear in footnote 2 of the State Grid Shandong Nov-2026 agency tariff:
  https://energydc.cn/policy/shandong/2026-11/e85da6ee-d2cc-11f1-a7f9-a21bc765dd91
- Dec-Feb: sharp 16-19; peak 7-9 and 19-21; valley 2-6 and 10-15 (deep valley 11-14); all other hours flat.
- Mar-Jun: sharp 17-22; peak 22-23; valley 8-15 (deep valley 11-14, but dzwww gives 10-14); all other hours flat.
- Jul-Aug: sharp 17-22; peak 16-17 and 22-23; valley 1-6; all other hours flat.
- Sep-Nov: sharp 17-20; peak 16-17 and 20-22; valley 9-15 (deep valley 11-14); all other hours flat.
- Float ratios: sharp +100%, peak +70%, valley -70%, deep valley -90%.

## Zhejiang (default = spring/autumn)
- Source: 浙发改价格〔2026〕112号, effective 2026-07-01. The hours are quoted from footnote 2 of the State Grid Zhejiang Jul-2026 agency tariff:
  https://energydc.cn/policy/zhejiang/2026-07/676a0e63-7344-11f1-bb9e-2611e034f7df
- Spring/autumn (Feb-Jun, Sep-Nov): peak 16-23; flat 7-11, 14-16, 23-24; valley 0-7, 11-14.
- Summer/winter (Jan, Jul, Aug, Dec): sharp 18-22; peak 16-18 and 22-23; flat and valley hours as in spring/autumn.
- Holidays: in the first 3 days of the May Day and National Day holidays, and throughout the Spring Festival, 0-9 is valley and 9-15 is deep valley.
- Ratios sharp:peak:flat:valley:deep valley = 2.05 : 1.85 : 1 : 0.4 : 0.2. They apply only to the on-grid, line-loss and system-operation components.

## Guangdong (default = non-sharp)
- Source: 粤发改价格〔2021〕331号, quoted in the footnote of the Guangdong agency tariff for Apr-2026 (Shantou region):
  https://www.shantou.gov.cn/attachment/0/150/150864/2524702.pdf
- Province-wide: peak 10-12 and 14-19; valley 0-8; all other hours flat. Peak : flat : valley = 1.7 : 1 : 0.38.
- Sharp: in Jul, Aug and Sep, and on other days when Guangzhou's daily maximum temperature is ≥35 °C, 11-12 and 15-17 are charged at peak × 1.25.

## 四川

川发改价格〔2025〕185号，2025 年 5 月 1 日起执行。春秋季 3–6、10、11 月，夏季 7–9 月，冬季 12–2 月。尖峰只在 7、8 月的 13–14 点、21–23 点。其他月份连续三日最高气温 ≥35℃ 时的灵活尖峰没有计入。

- 全文转录：https://energydc.cn/policy/sichuan/2025-04/f418576c-c53b-11f0-8d36-46a1f660a16d
- 解读：https://sichuan.scol.com.cn/ggxw/202504/82958695.html

## 北京

北京市发展和改革委员会 京发改规〔2023〕11号，2023 年 9 月 1 日起。时段全年相同：高峰 10–13、17–22，平段 7–10、13–17、22–23，低谷 23–7。尖峰：7、8 月 11–13、16–17，12、1 月 18–21。两部制价比 1.6:1:0.4，尖峰在高峰上再上浮 20%。

- 原文：https://fgw.beijing.gov.cn/fgwzwgk/2024zcwj/bwgfxwj/202308/t20230821_3718725.htm

## 湖北

湖北省发展和改革委员会 鄂发改价管〔2024〕77号（转载），2024 年 5 月 1 日起。尖峰 7、8 月 20–22，其他月 18–20；高峰 7、8 月 16–20、22–24，其他月 16–18、20–24；平段 6–12、14–16；低谷 0–6、12–14。2026 年起直接参与市场的用户不再执行政府规定的分时电价，只有代理购电用户执行。

- 转载全文：https://www.gdshe.org/article/21955.html


## 安徽

皖发改价格〔2025〕302号（北极星转载，未读到官网原文；文号只来自搜索摘要，B），2025 年 7 月 1 日起。春秋季 2–6、10–11 月：高峰 6–8、16–22，低谷 11–14、23–6；夏季 7–9 月：高峰 16–24，低谷 2–9、11–13；冬季 1、12 月：高峰 15–23，低谷 12–14、23–6，其余为平段。尖峰（7/15–8/31 的 20–22 点，12/15–1/31 的 19–21 点）只对 315 kVA 及以上两部制工业用户，校园和机关不适用，表里不放尖峰。2026 年起直接入市用户不再执行行政分时（媒体报道，C）。

- 电价：国网安徽 2026 年 5 月官方电价表（A）：https://www.95598.cn/omg-static//omg-static/99304272167121337245300199

## 辽宁

澎湃政务转载的辽宁省 2023 版分时政策（未读到文号和落款日期，B），2023 年 9 月 1 日起，100 kVA 及以上工商业。7、8、1、12 月：尖峰 17–19，高峰 7:30–10:30、16–21（含尖峰），低谷 11:30–12:30、22–5；其他月份没有尖峰。半小时的边界按整点取整：7:30–10:30 取 8–10 点，11:30–12:30 取 12 点，22:00–5:00 取 22–4 点。该版本是否仍为代理购电用户的现行时段没有核实；2026 年起直接入市用户取消行政分时（C）。

- 电价：能耀科技整理的 2026 年 12 月代理购电价格（B）：https://www.nengy.net/data-price.html
