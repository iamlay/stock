export const IOS_APP_STORE_URL =
  "https://apps.apple.com/us/app/%E5%AE%88%E6%81%AF-etf%E4%B8%8E%E7%BA%A2%E5%88%A9%E6%94%B6%E6%81%AF%E6%8A%95%E7%A0%94/id6842870206?l=zh-Hans-CN";

export const IOS_APP_META = {
  name: "守息",
  fullName: "守息 - ETF与红利收息投研",
  appId: "6842870206",
  minVersion: "iOS 17.0+",
  priceLabel: "免费下载 · 含可选会员",
  qrImage: "/ios-app/app-store-qr.svg",
  regionBadge: "非中国大陆区 App Store",
  regionShortNote: "仅限非中国大陆地区 Apple ID 下载（如美区 / 港区 / 日区 / 台区等）",
  regionDetailedNote:
    "守息 iOS 客户端目前仅在中国大陆以外地区的 App Store 上架（美区、港区、日区、台区、新加坡区等均支持）。请使用非中国大陆区 Apple ID 登录 App Store 后下载；安装完成后切回常用账号不影响正常使用。",
} as const;

export type IosScreenshot = {
  key: string;
  tab: string;
  title: string;
  caption: string;
  src: string;
};

export const IOS_SCREENSHOTS: readonly IosScreenshot[] = [
  {
    key: "market",
    tab: "市场概览",
    title: "看得懂的市场与 ETF 概览",
    caption: "100 只精选 ETF、分类热力与 5,100+ 标的覆盖，打开即见市场温度。",
    src: "/ios-app/01-market-overview.webp",
  },
  {
    key: "income",
    tab: "收息日历",
    title: "私密收息账本与分红日历",
    caption: "年度实收与待收汇总，支持 Face ID 隐私锁与除权派息日一键加系统日历。",
    src: "/ios-app/06-income-calendar.webp",
  },
  {
    key: "etf",
    tab: "ETF 投研",
    title: "ETF 估值分位与分类筛选",
    caption: "红利、现金流、宽基、跨境多维横评，PE 分位与股息率口径公开透明。",
    src: "/ios-app/02-etf-research.webp",
  },
  {
    key: "strategy",
    tab: "策略回测",
    title: "无未来函数的规则策略实验室",
    caption: "8 套公开规则策略手机端随时调参复现，T+1 开盘成交、最大回撤一目了然。",
    src: "/ios-app/03-strategy-backtest.webp",
  },
  {
    key: "stocks",
    tab: "红利个股",
    title: "A 股高股息筛选与深度工具",
    caption: "股息网格、布林位置、财务追踪与历史分红档案，在移动端同样完整。",
    src: "/ios-app/04-dividend-stocks.webp",
  },
  {
    key: "alerts",
    tab: "自选监控",
    title: "自选行情监控与桌面小组件",
    caption: "关键估值与价格提醒不漏看，支持 iOS 主屏幕小组件随时查看自选动态。",
    src: "/ios-app/05-watchlist-alerts.webp",
  },
] as const;

export const IOS_NATIVE_HIGHLIGHTS = [
  {
    index: "01",
    tag: "隐私优先",
    title: "Face ID / Touch ID 私密持仓锁",
    body: "持仓金额与收息账本支持生物识别解锁，切回桌面或多任务界面自动隐私保护，公共场合看盘更安心。",
  },
  {
    index: "02",
    tag: "收息提醒",
    title: "分红日历一键写入系统日历",
    body: "自动梳理年度已实收与待收分红，关键除权除息日与派息到账日一键加入 iPhone 日历提醒。",
  },
  {
    index: "03",
    tag: "原生高效",
    title: "桌面小组件 + 券商截图导入",
    body: "主屏幕小组件随时瞥一眼自选行情；新增持仓支持直接导入券商持仓截图 OCR 识别，省去手工逐条录入。",
  },
  {
    index: "04",
    tag: "全端互通",
    title: "与 StockLab 网页端实时同步",
    body: "同一账号登录，自选列表、私密持仓、收息账本、策略回测历史与会员权益在桌面网页和 iPhone 间无缝衔接。",
  },
] as const;

export const IOS_DOWNLOAD_STEPS = [
  {
    step: "01",
    title: "切换非中国大陆区 Apple ID",
    body: "打开 iPhone 上的 App Store，点击右上角头像，滑到底部退出当前账号，登录美区、港区、日区、台区或新加坡区等海外 Apple ID（仅需在 App Store 切换，无需退出系统 iCloud）。",
  },
  {
    step: "02",
    title: "直达页面或搜索「守息」",
    body: "使用 iPhone 扫描本页二维码、点击「前往 App Store 下载」按钮，或在 App Store 搜索栏输入「守息」即可找到「守息 - ETF与红利收息投研」并免费获取。",
  },
  {
    step: "03",
    title: "登录同步，随时切回原账号",
    body: "下载完成后可立即在 App Store 切回原 Apple ID，不影响守息的日常使用；登录您的 StockLab 账号后，网页端数据与会员权益自动同步。",
  },
] as const;

export const IOS_DOWNLOAD_FAQS = [
  {
    question: "为什么点击下载链接后提示「App 不可用」或「当前国家或地区尚未提供」？",
    answer:
      "目前「守息」仅在中国大陆以外的地区（如美国、中国香港、日本、中国台湾、新加坡等）App Store 上架。如果您当前 App Store 登录的是中国大陆区 Apple ID，就会出现该提示。请先在 App Store 内切换为非中国大陆区 Apple ID 后重新打开链接或搜索「守息」。",
  },
  {
    question: "切换 App Store 账号会影响手机里的照片、iCloud 或微信数据吗？",
    answer:
      "不会。您只需要在「App Store」应用内右上角头像处退出并切换账号，不需要退出系统「设置」顶部的 iCloud 账号，本机照片、联系人、备忘录及已安装应用的数据均不受影响。",
  },
  {
    question: "下载后切回中国大陆区 Apple ID，还能正常使用和同步数据吗？",
    answer:
      "可以正常使用。切回原账号后，守息的账号登录、行情查看、私密持仓、收息账本和网页端云同步都不会受到任何影响；未来需要升级新版本时，在 App Store 临时切回下载用的海外账号点击更新即可。",
  },
  {
    question: "暂时没有非中国大陆区 Apple ID，手机上怎么用更顺手？",
    answer:
      "您无需折腾账号，直接用手机 Safari 访问 stock.iamlay.com 即可使用完整的投研与收息账本功能。点击浏览器底部「分享」按钮，选择「添加到主屏幕」，即可在桌面生成图标，获得接近原生全屏的浏览体验。",
  },
] as const;
