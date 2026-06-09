import { useState, useEffect } from "react";
import { fmtCrore } from "@/lib/format";

const EMPTY_STOCK = null as any;
const EMPTY_PRICE: any[] = [];
const EMPTY_FIN = { annual: [] as any[], quarterly: [] as any[] };
const EMPTY_SH: any[] = [];

// Shared compact ₹-crore formatter (keeps card/table/chip numbers consistent).
const fmtCr = fmtCrore;

export function useStockData(ticker: string = "RELIANCE") {
  const [data, setData] = useState({
    stockData: EMPTY_STOCK,
    priceHistory: EMPTY_PRICE,
    financialData: EMPTY_FIN,
    shareholding: EMPTY_SH,
    isLoading: true,
    error: null as string | null
  });

  useEffect(() => {
    let isMounted = true;
    async function fetchData() {
      if (!ticker) {
        // No stock selected → market-overview view handles the UI; idle the hook.
        setData({ stockData: EMPTY_STOCK, priceHistory: EMPTY_PRICE, financialData: EMPTY_FIN, shareholding: EMPTY_SH, isLoading: false, error: null });
        return;
      }
      setData(prev => ({ ...prev, isLoading: true, error: null }));
      try {
        const res = await fetch(`/api/stock/${encodeURIComponent(ticker)}`);
        const result = await res.json();

        if (!result.success) {
          if (isMounted) {
            setData({
              stockData: EMPTY_STOCK,
              priceHistory: EMPTY_PRICE,
              financialData: EMPTY_FIN,
              shareholding: EMPTY_SH,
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
          // shares_outstanding × price = market cap in ₹; ÷1e7 → ₹ crore, then compact-format.
          marketCap: latestYear && latestYear.shares_outstanding
            ? fmtCr((latestYear.shares_outstanding * currentPrice) / 10000000)
            : "-",
          // AMFI market-cap category (Large / Mid / Small / Micro) from companies table
          capCategory: result.cap_category || null,
          exchange: result.exchange || "NSE",
          pe: latestYear && latestYear.eps > 0 ? (currentPrice / latestYear.eps).toFixed(1) : "-",
          eps: latestYear ? latestYear.eps : "-",
          bookValue: latestYear ? latestYear.book_value_per_share : "-",
          roe: latestYear && latestYear.equity ? ((latestYear.net_profit / latestYear.equity) * 100).toFixed(1) : "-",
          roce: "-",
          debtToEquity:
            latestYear && latestYear.debt != null && latestYear.equity
              ? (latestYear.debt / latestYear.equity).toFixed(2)
              : "-",
          dividendYield:
            result.dividend_yield != null ? `${Number(result.dividend_yield).toFixed(2)}%` : "-",
          cashEquivalents:
            latestYear && latestYear.cash_equivalents != null
              ? fmtCr(latestYear.cash_equivalents)
              : "-",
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
        // EPS is annual — map each price date to the EPS of the most recent fiscal
        // year published as of that date (a step function), so the EPS bars and the
        // P/E line reflect changing earnings over time instead of one flat value.
        const earningsSeries = Array.isArray(result.earnings)
          ? [...result.earnings]
              .filter((e: any) => e && e.date && e.eps != null)
              .sort((a: any, b: any) => String(a.date).localeCompare(String(b.date)))
          : [];
        const epsAsOf = (dateStr: string): number => {
          let v = 0;
          for (const e of earningsSeries) {
            if (String(e.date) <= dateStr) v = Number(e.eps) || 0;
            else break;
          }
          return v;
        };

        const newPriceHistory = [];
        if (result.dates && result.dates.length > 0) {
            for (let i = 0; i < result.dates.length; i++) {
                const eps = epsAsOf(result.dates[i]);
                // Split/bonus-adjusted close so the trend line and P/E aren't distorted by corporate actions.
                const px = result.adjclose && result.adjclose[i] != null ? result.adjclose[i] : result.close[i];
                newPriceHistory.push({
                    date: result.dates[i], // Full YYYY-MM-DD date
                    price: px,
                    open: result.open?.[i] ?? null,
                    high: result.high?.[i] ?? null,
                    low: result.low?.[i] ?? null,
                    volume: result.volume?.[i] ?? null,
                    eps: eps,
                    pe: eps > 0 ? parseFloat((px / eps).toFixed(1)) : 0
                });
            }
        }

        // Quarterly financials live at a separate endpoint (/api/stock has only annual).
        let quarterlyRows: any[] = [];
        try {
          const qres = await fetch(`/api/quarterly/${encodeURIComponent(ticker)}`);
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
            shareholding: Array.isArray(result.shareholding) ? result.shareholding : EMPTY_SH,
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
