import { useState, useEffect } from "react";

const EMPTY_STOCK = null as any;
const EMPTY_PRICE: any[] = [];
const EMPTY_FIN = { annual: [] as any[], quarterly: [] as any[] };

export function useStockData(ticker: string = "RELIANCE") {
  const [data, setData] = useState({
    stockData: EMPTY_STOCK,
    priceHistory: EMPTY_PRICE,
    financialData: EMPTY_FIN,
    isLoading: true,
    error: null as string | null
  });

  useEffect(() => {
    let isMounted = true;
    async function fetchData() {
      setData(prev => ({ ...prev, isLoading: true, error: null }));
      try {
        const res = await fetch(`/api/stock/${ticker}`);
        const result = await res.json();

        if (!result.success) {
          if (isMounted) {
            setData({
              stockData: EMPTY_STOCK,
              priceHistory: EMPTY_PRICE,
              financialData: EMPTY_FIN,
              isLoading: false,
              error: result.error || `No data available for ${ticker}`
            });
          }
          return;
        }
        if (!isMounted) return;

        // Transform backend data to frontend format
        
        // Stock Data
        const annualData = result.annual_data || [];
        const latestYear = annualData.length > 0 ? annualData[annualData.length - 1] : null;
        const currentPrice = result.close && result.close.length > 0 ? result.close[result.close.length - 1] : 0;
        const prevPrice = result.close && result.close.length > 1 ? result.close[result.close.length - 2] : currentPrice;
        const change = currentPrice - prevPrice;
        const changePercent = prevPrice > 0 ? (change / prevPrice) * 100 : 0;
        
        const newStockData = {
          ticker: result.symbol || ticker,
          name: result.company_name || ticker,
          sector: result.sector || "Unknown",
          price: currentPrice,
          change: change,
          changePercent: changePercent,
          volume: result.volume && result.volume.length > 0 ? result.volume[result.volume.length - 1].toLocaleString() : "0",
          avgVolume: "0",
          marketCap: latestYear && latestYear.shares_outstanding ? `₹${((latestYear.shares_outstanding * currentPrice) / 10000000).toFixed(2)}L Cr` : "-",
          pe: latestYear && latestYear.eps > 0 ? (currentPrice / latestYear.eps).toFixed(1) : "-",
          eps: latestYear ? latestYear.eps : "-",
          bookValue: latestYear ? latestYear.book_value_per_share : "-",
          roe: latestYear && latestYear.equity ? ((latestYear.net_profit / latestYear.equity) * 100).toFixed(1) : "-",
          roce: "-",
          debtToEquity: "-", // Could calculate if debt is available
          dividendYield: "-",
          cashEquivalents: "-",
          high52Week: Math.max(...(result.high || [0]).slice(-250)),
          low52Week: Math.min(...(result.low || [0]).slice(-250)),
          dayHigh: result.high && result.high.length > 0 ? result.high[result.high.length - 1] : currentPrice,
          dayLow: result.low && result.low.length > 0 ? result.low[result.low.length - 1] : currentPrice,
          open: result.open && result.open.length > 0 ? result.open[result.open.length - 1] : currentPrice,
          prevClose: prevPrice
        };

        // Price History (Monthly aggregation or just taking last 12 data points)
        // For simplicity, we just use the earnings array and map it to price history if needed,
        // or just use the last few prices
        const newPriceHistory = [];
        if (result.dates && result.dates.length > 0) {
            for (let i = 0; i < result.dates.length; i++) {
                const eps = result.earnings && result.earnings.length > 0 ? result.earnings[result.earnings.length-1].eps : 0;
                // Split/bonus-adjusted close so the trend line and P/E aren't distorted by corporate actions.
                const px = result.adjclose && result.adjclose[i] != null ? result.adjclose[i] : result.close[i];
                newPriceHistory.push({
                    date: result.dates[i], // Full YYYY-MM-DD date
                    price: px,
                    eps: eps,
                    pe: eps > 0 ? parseFloat((px / eps).toFixed(1)) : 0
                });
            }
        }

        // Quarterly financials live at a separate endpoint (/api/stock has only annual).
        let quarterlyRows: any[] = [];
        try {
          const qres = await fetch(`/api/quarterly/${ticker}`);
          const qjson = await qres.json();
          if (qjson?.success && Array.isArray(qjson.quarterly)) {
            quarterlyRows = qjson.quarterly.map((d: any) => ({
              quarter: d.label || `Q${d.quarter} FY${d.year}`,
              revenue: d.revenue || 0,
              ebitda: d.ebitda || 0,
              netProfit: d.net_profit || 0,
              cashFlow: 0,
              debt: 0,
            })).slice(-8);
          }
        } catch { /* quarterly stays empty on failure */ }

        // Financial Data
        const newFinData = {
          annual: annualData.map((d: any) => ({
            year: `FY${d.year.toString().slice(-2)}`,
            revenue: d.revenue || 0,
            ebitda: d.ebitda || 0,
            netProfit: d.net_profit || 0,
            cashFlow: 0,
            debt: 0
          })).slice(-5),
          quarterly: quarterlyRows
        };

        if (isMounted) {
          setData({
            stockData: newStockData as any,
            priceHistory: newPriceHistory,
            financialData: newFinData,
            isLoading: false,
            error: null
          });
        }

      } catch (err: any) {
        if (isMounted) {
          setData(prev => ({ ...prev, isLoading: false, error: err.message }));
        }
      }
    }
    
    fetchData();
    return () => { isMounted = false; };
  }, [ticker]);

  return data;
}
