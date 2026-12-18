"""Curated Taiwan stock & ETF universe (TWSE .TW and TPEx .TWO).

Focuses on high-dividend ETFs, broad-market ETFs, popular bond ETFs (listed on TPEx),
and core dividend-paying Taiwan equities. Keeps the dataset lean and reliable for
post-market EOD syncs without pulling all 1,800+ listed symbols.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TwInstrumentSeed:
    code: str  # Canonical DB code, e.g. "00878.TW", "00687B.TWO", "2330.TW"
    raw_code: str  # Exchange / FinMind ticker, e.g. "00878", "00687B", "2330"
    name: str  # Traditional Chinese display name (official TWSE/TPEx naming)
    type: str  # "etf" | "stock"
    exchange: str  # "TWSE" | "TPEX"
    category: str  # ETF category or stock industry label
    lot_size: int = 1000
    tracked_index: str | None = None
    dividend_freq: str | None = None  # "月配" | "季配" | "半年配" | "年配"


TW_ETF_UNIVERSE: tuple[TwInstrumentSeed, ...] = (
    # 高股息 ETF (14)
    TwInstrumentSeed("0056.TW", "0056", "元大高股息", "etf", "TWSE", "高股息", 1000, "臺灣高股息指數", "季配"),
    TwInstrumentSeed("00878.TW", "00878", "國泰永續高股息", "etf", "TWSE", "高股息", 1000, "MSCI臺灣ESG永續高股息精選30指數", "季配"),
    TwInstrumentSeed("00919.TW", "00919", "群益台灣精選高息", "etf", "TWSE", "高股息", 1000, "臺灣精選高息指數", "季配"),
    TwInstrumentSeed("00929.TW", "00929", "復華台灣科技優息", "etf", "TWSE", "高股息", 1000, "特選臺灣科技優息指數", "月配"),
    TwInstrumentSeed("00713.TW", "00713", "元大台灣高息低波", "etf", "TWSE", "高股息", 1000, "特選高股息低波動指數", "季配"),
    TwInstrumentSeed("00915.TW", "00915", "凱基優選高股息30", "etf", "TWSE", "高股息", 1000, "臺灣多因子優選高股息30指數", "季配"),
    TwInstrumentSeed("00918.TW", "00918", "大華優利高填息30", "etf", "TWSE", "高股息", 1000, "特選臺灣優利高填息30指數", "季配"),
    TwInstrumentSeed("00940.TW", "00940", "元大台灣價值高息", "etf", "TWSE", "高股息", 1000, "臺灣價值高息指數", "月配"),
    TwInstrumentSeed("00939.TW", "00939", "統一台灣高息動能", "etf", "TWSE", "高股息", 1000, "特選臺灣高息動能指數", "月配"),
    TwInstrumentSeed("00900.TW", "00900", "富邦特選高股息30", "etf", "TWSE", "高股息", 1000, "特選臺灣高股息30指數", "月配"),
    TwInstrumentSeed("00927.TW", "00927", "群益半導體收益", "etf", "TWSE", "高股息", 1000, "臺灣半導體收益指數", "季配"),
    TwInstrumentSeed("00934.TW", "00934", "中信成長高股息", "etf", "TWSE", "高股息", 1000, "臺灣優選成長高股息指數", "月配"),
    TwInstrumentSeed("00936.TW", "00936", "台新永續高息中小", "etf", "TWSE", "高股息", 1000, "臺灣永續高息中小型股指數", "月配"),
    TwInstrumentSeed("00946.TW", "00946", "群益科技高息成長", "etf", "TWSE", "高股息", 1000, "特選臺灣科技高息成長指數", "月配"),
    # 市值型 / 寬基 ETF (10)
    TwInstrumentSeed("0050.TW", "0050", "元大台灣50", "etf", "TWSE", "市值型", 1000, "臺灣50指數", "半年配"),
    TwInstrumentSeed("006208.TW", "006208", "富邦台50", "etf", "TWSE", "市值型", 1000, "臺灣50指數", "半年配"),
    TwInstrumentSeed("00850.TW", "00850", "元大臺灣ESG永續", "etf", "TWSE", "市值型", 1000, "臺灣永續指數", "季配"),
    TwInstrumentSeed("00692.TW", "00692", "富邦公司治理", "etf", "TWSE", "市值型", 1000, "臺灣公司治理100指數", "半年配"),
    TwInstrumentSeed("00922.TW", "00922", "國泰台灣領袖50", "etf", "TWSE", "市值型", 1000, "MSCI台灣領袖50精選指數", "半年配"),
    TwInstrumentSeed("00923.TW", "00923", "群益台ESG低碳50", "etf", "TWSE", "市值型", 1000, "臺灣ESG低碳50指數", "半年配"),
    TwInstrumentSeed("0051.TW", "0051", "元大中型100", "etf", "TWSE", "市值型", 1000, "臺灣中型100指數", "年配"),
    TwInstrumentSeed("0052.TW", "0052", "富邦科技", "etf", "TWSE", "市值型", 1000, "臺灣資訊科技指數", "年配"),
    TwInstrumentSeed("00881.TW", "00881", "國泰台灣5G+", "etf", "TWSE", "市值型", 1000, "臺灣5G+通訊指數", "半年配"),
    TwInstrumentSeed("00891.TW", "00891", "中信關鍵半導體", "etf", "TWSE", "市值型", 1000, "ICE FactSet臺灣ESG永續關鍵半導體指數", "季配"),
    # 債券型 ETF (10, TPEx 上櫃為主)
    TwInstrumentSeed("00679B.TWO", "00679B", "元大美債20年", "etf", "TPEX", "債券型", 1000, "ICE美國政府20+年期債券指數", "季配"),
    TwInstrumentSeed("00687B.TWO", "00687B", "國泰20年美債", "etf", "TPEX", "債券型", 1000, "彭博20年期以上美國公債指數", "季配"),
    TwInstrumentSeed("00937B.TWO", "00937B", "群益ESG投等債20+", "etf", "TPEX", "債券型", 1000, "ICE ESG 20年期以上BBB級成熟市場大型美元公司債指數", "月配"),
    TwInstrumentSeed("00720B.TWO", "00720B", "元大投資級公司債", "etf", "TPEX", "債券型", 1000, "彭博美國20+年期BBB公司債流動性指數", "季配"),
    TwInstrumentSeed("00751B.TWO", "00751B", "元大AAA至A公司債", "etf", "TPEX", "債券型", 1000, "彭博美國20+年期AAA-A公司債流動性指數", "季配"),
    TwInstrumentSeed("00772B.TWO", "00772B", "中信高評級公司債", "etf", "TPEX", "債券型", 1000, "彭博10年期以上高評級美元公司債指數", "月配"),
    TwInstrumentSeed("00725B.TWO", "00725B", "國泰投資級公司債", "etf", "TPEX", "債券型", 1000, "彭博10年期以上BBB美元息收公司債指數", "季配"),
    TwInstrumentSeed("00719B.TWO", "00719B", "元大美債1-3", "etf", "TPEX", "債券型", 1000, "ICE美國政府1-3年期債券指數", "季配"),
    TwInstrumentSeed("00933B.TWO", "00933B", "國泰10Y+金融債", "etf", "TPEX", "債券型", 1000, "彭博10年以上美元金融債券指數", "月配"),
    TwInstrumentSeed("00740B.TWO", "00740B", "富邦全球投等債", "etf", "TPEX", "債券型", 1000, "彭博10年期以上BBB美元息收公司債指數", "季配"),
)

TW_STOCK_UNIVERSE: tuple[TwInstrumentSeed, ...] = (
    # 金融保險 (15)
    TwInstrumentSeed("2881.TW", "2881", "富邦金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2882.TW", "2882", "國泰金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2884.TW", "2884", "玉山金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2886.TW", "2886", "兆豐金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2891.TW", "2891", "中信金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2892.TW", "2892", "第一金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("5880.TW", "5880", "合庫金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2880.TW", "2880", "華南金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2885.TW", "2885", "元大金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2887.TW", "2887", "台新金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2890.TW", "2890", "永豐金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2883.TW", "2883", "凱基金", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2801.TW", "2801", "彰銀", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2812.TW", "2812", "台中銀", "stock", "TWSE", "金融保險"),
    TwInstrumentSeed("2834.TW", "2834", "臺企銀", "stock", "TWSE", "金融保險"),
    # 半導體與電子權值 (15)
    TwInstrumentSeed("2330.TW", "2330", "台積電", "stock", "TWSE", "半導體", dividend_freq="季配"),
    TwInstrumentSeed("2317.TW", "2317", "鴻海", "stock", "TWSE", "其他電子"),
    TwInstrumentSeed("2454.TW", "2454", "聯發科", "stock", "TWSE", "半導體", dividend_freq="半年配"),
    TwInstrumentSeed("2308.TW", "2308", "台達電", "stock", "TWSE", "電子零組件"),
    TwInstrumentSeed("2303.TW", "2303", "聯電", "stock", "TWSE", "半導體"),
    TwInstrumentSeed("3711.TW", "3711", "日月光投控", "stock", "TWSE", "半導體"),
    TwInstrumentSeed("2382.TW", "2382", "廣達", "stock", "TWSE", "電腦及週邊"),
    TwInstrumentSeed("2357.TW", "2357", "華碩", "stock", "TWSE", "電腦及週邊"),
    TwInstrumentSeed("2301.TW", "2301", "光寶科", "stock", "TWSE", "電腦及週邊", dividend_freq="半年配"),
    TwInstrumentSeed("3231.TW", "3231", "緯創", "stock", "TWSE", "電腦及週邊"),
    TwInstrumentSeed("2324.TW", "2324", "仁寶", "stock", "TWSE", "電腦及週邊"),
    TwInstrumentSeed("2356.TW", "2356", "英業達", "stock", "TWSE", "電腦及週邊"),
    TwInstrumentSeed("4938.TW", "4938", "和碩", "stock", "TWSE", "電腦及週邊"),
    TwInstrumentSeed("3034.TW", "3034", "聯詠", "stock", "TWSE", "半導體"),
    TwInstrumentSeed("2474.TW", "2474", "可成", "stock", "TWSE", "其他電子", dividend_freq="半年配"),
    # 電信與公用防禦 (6)
    TwInstrumentSeed("2412.TW", "2412", "中華電", "stock", "TWSE", "通信網路"),
    TwInstrumentSeed("3045.TW", "3045", "台灣大", "stock", "TWSE", "通信網路"),
    TwInstrumentSeed("4904.TW", "4904", "遠傳", "stock", "TWSE", "通信網路"),
    TwInstrumentSeed("9917.TW", "9917", "中保科", "stock", "TWSE", "其他"),
    TwInstrumentSeed("9925.TW", "9925", "新保", "stock", "TWSE", "其他"),
    TwInstrumentSeed("8926.TW", "8926", "台汽電", "stock", "TWSE", "油電燃氣"),
    # 傳產 / 食品 / 航運 / 民生 (14)
    TwInstrumentSeed("1216.TW", "1216", "統一", "stock", "TWSE", "食品工業"),
    TwInstrumentSeed("2912.TW", "2912", "統一超", "stock", "TWSE", "貿易百貨"),
    TwInstrumentSeed("1210.TW", "1210", "大成", "stock", "TWSE", "食品工業"),
    TwInstrumentSeed("1215.TW", "1215", "卜蜂", "stock", "TWSE", "食品工業"),
    TwInstrumentSeed("1101.TW", "1101", "台泥", "stock", "TWSE", "水泥工業"),
    TwInstrumentSeed("1102.TW", "1102", "亞泥", "stock", "TWSE", "水泥工業"),
    TwInstrumentSeed("2002.TW", "2002", "中鋼", "stock", "TWSE", "鋼鐵工業"),
    TwInstrumentSeed("1301.TW", "1301", "台塑", "stock", "TWSE", "塑膠工業"),
    TwInstrumentSeed("1303.TW", "1303", "南亞", "stock", "TWSE", "塑膠工業"),
    TwInstrumentSeed("2603.TW", "2603", "長榮", "stock", "TWSE", "航運業"),
    TwInstrumentSeed("2609.TW", "2609", "陽明", "stock", "TWSE", "航運業"),
    TwInstrumentSeed("2618.TW", "2618", "長榮航", "stock", "TWSE", "航運業"),
    TwInstrumentSeed("5871.TW", "5871", "中租-KY", "stock", "TWSE", "其他"),
    TwInstrumentSeed("2207.TW", "2207", "和泰車", "stock", "TWSE", "汽車工業"),
)

TW_UNIVERSE: tuple[TwInstrumentSeed, ...] = TW_ETF_UNIVERSE + TW_STOCK_UNIVERSE
TW_BY_CODE: dict[str, TwInstrumentSeed] = {item.code: item for item in TW_UNIVERSE}
TW_BY_RAW: dict[str, TwInstrumentSeed] = {item.raw_code: item for item in TW_UNIVERSE}
