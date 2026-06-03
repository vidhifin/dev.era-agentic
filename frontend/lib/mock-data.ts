// Mock data for the stock analytics platform

export const stockData = {
  ticker: "RELIANCE",
  name: "Reliance Industries Ltd",
  sector: "Oil & Gas / Conglomerate",
  price: 2847.35,
  change: 42.15,
  changePercent: 1.50,
  volume: "12.4M",
  avgVolume: "9.8M",
  marketCap: "₹19.25L Cr",
  pe: 28.4,
  eps: 100.26,
  bookValue: 1124.50,
  roe: 9.2,
  roce: 10.8,
  debtToEquity: 0.42,
  dividendYield: 0.35,
  cashEquivalents: "₹1.89L Cr",
  high52Week: 3024.90,
  low52Week: 2220.30,
  dayHigh: 2865.00,
  dayLow: 2812.40,
  open: 2820.00,
  prevClose: 2805.20
};

export const priceHistory = [
  { date: "Jan", price: 2450, eps: 92, pe: 26.6 },
  { date: "Feb", price: 2520, eps: 94, pe: 26.8 },
  { date: "Mar", price: 2380, eps: 91, pe: 26.2 },
  { date: "Apr", price: 2650, eps: 96, pe: 27.6 },
  { date: "May", price: 2720, eps: 98, pe: 27.8 },
  { date: "Jun", price: 2580, eps: 95, pe: 27.2 },
  { date: "Jul", price: 2800, eps: 99, pe: 28.3 },
  { date: "Aug", price: 2920, eps: 101, pe: 28.9 },
  { date: "Sep", price: 2780, eps: 98, pe: 28.4 },
  { date: "Oct", price: 2650, eps: 96, pe: 27.6 },
  { date: "Nov", price: 2750, eps: 99, pe: 27.8 },
  { date: "Dec", price: 2847, eps: 100, pe: 28.4 },
];

export const financialData = {
  annual: [
    { year: "FY24", revenue: 954673, ebitda: 178543, netProfit: 79020, cashFlow: 125000, debt: 298000 },
    { year: "FY23", revenue: 876854, ebitda: 162340, netProfit: 66702, cashFlow: 108000, debt: 312000 },
    { year: "FY22", revenue: 792756, ebitda: 145000, netProfit: 60705, cashFlow: 95000, debt: 325000 },
    { year: "FY21", revenue: 539238, ebitda: 98000, netProfit: 49128, cashFlow: 78000, debt: 342000 },
    { year: "FY20", revenue: 611645, ebitda: 112000, netProfit: 39588, cashFlow: 65000, debt: 358000 },
  ],
  quarterly: [
    { quarter: "Q3 FY25", revenue: 258027, ebitda: 48920, netProfit: 21930, cashFlow: 34000, debt: 285000 },
    { quarter: "Q2 FY25", revenue: 245678, ebitda: 46500, netProfit: 20150, cashFlow: 31500, debt: 290000 },
    { quarter: "Q1 FY25", revenue: 236890, ebitda: 44800, netProfit: 19450, cashFlow: 30200, debt: 295000 },
    { quarter: "Q4 FY24", revenue: 252340, ebitda: 47200, netProfit: 20800, cashFlow: 33000, debt: 298000 },
    { quarter: "Q3 FY24", revenue: 243567, ebitda: 45600, netProfit: 19800, cashFlow: 31000, debt: 302000 },
  ]
};

export const sectorComparison = {
  metrics: ["P/E Ratio", "ROE %", "ROCE %", "Debt/Equity", "Revenue Growth %", "Profit Margin %"],
  stock: [28.4, 9.2, 10.8, 0.42, 8.9, 8.3],
  sectorMedian: [22.5, 12.5, 14.2, 0.55, 6.2, 6.8],
  sectorBest: [35.2, 18.4, 22.1, 0.25, 15.8, 14.2],
};

export const aiChatHistory = [
  {
    role: "user" as const,
    message: "What were the key margin pressures discussed in the Q3 FY25 concall?"
  },
  {
    role: "assistant" as const,
    message: "Based on the Q3 FY25 earnings call transcript, management highlighted several margin pressures:\n\n**1. Refining Margins (GRMs)**\nGross Refining Margins declined to $8.2/bbl from $10.5/bbl in Q2, primarily due to:\n- Oversupply from new Middle Eastern refineries\n- Weaker demand from European markets\n- Inventory losses from crude price volatility\n\n**2. Petrochemical Spreads**\nPolymer spreads contracted by ~15% QoQ due to:\n- Chinese capacity additions flooding Asian markets\n- Sluggish downstream demand in packaging sector\n\n**3. Telecom ARPU**\nWhile ARPU grew 4% QoQ to ₹203.3, management noted competitive intensity remains high with limited pricing power in the near term.\n\nManagement expects margin recovery in H2 as refining supply-demand normalizes."
  }
];

export const aiSources = [
  { name: "Q3 FY25 Earnings Call Transcript", type: "transcript", pages: "12-18, 24-26" },
  { name: "FY24 Annual Report", type: "pdf", pages: "45-52" },
  { name: "Investor Presentation Q3", type: "pdf", pages: "8-12" },
  { name: "CRISIL Sector Report", type: "pdf", pages: "3-5" },
];

export const watchlist = [
  { ticker: "TCS", name: "Tata Consultancy", price: 4125.50, change: 1.2, sector: "IT" },
  { ticker: "HDFCBANK", name: "HDFC Bank", price: 1678.90, change: -0.8, sector: "Banking" },
  { ticker: "INFY", name: "Infosys", price: 1892.30, change: 0.5, sector: "IT" },
  { ticker: "ICICIBANK", name: "ICICI Bank", price: 1245.60, change: 2.1, sector: "Banking" },
  { ticker: "BHARTIARTL", name: "Bharti Airtel", price: 1567.80, change: -0.3, sector: "Telecom" },
];

export const sectorData = [
  { name: "IT Services", stocks: 45, avgPE: 28.5, ytdReturn: 12.4 },
  { name: "Banking", stocks: 38, avgPE: 15.2, ytdReturn: 8.7 },
  { name: "Pharma", stocks: 32, avgPE: 32.1, ytdReturn: -2.3 },
  { name: "Auto", stocks: 28, avgPE: 24.8, ytdReturn: 18.9 },
  { name: "Oil & Gas", stocks: 18, avgPE: 12.4, ytdReturn: 5.2 },
  { name: "FMCG", stocks: 25, avgPE: 45.2, ytdReturn: 3.8 },
];

export const macroIndicators = [
  { name: "Nifty 50", value: "24,823.15", change: "+0.82%", isPositive: true },
  { name: "Sensex", value: "81,765.32", change: "+0.75%", isPositive: true },
  { name: "India VIX", value: "13.45", change: "-5.2%", isPositive: true },
  { name: "USD/INR", value: "83.42", change: "+0.12%", isPositive: false },
  { name: "10Y G-Sec", value: "7.12%", change: "-2bps", isPositive: true },
  { name: "FII Net", value: "-₹1,245 Cr", change: "", isPositive: false },
];
