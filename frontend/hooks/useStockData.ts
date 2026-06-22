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
    corporateActions: [] as any[],
    isLoading: true,
    error: null as string | null
  });

  useEffect(() => {
    let isMounted = true;
    async function fetchData() {
      if (!ticker) {
        // No stock selected → market-overview view handles the UI; idle the hook.
        setData({ stockData: EMPTY_STOCK, priceHistory: EMPTY_PRICE, financialData: EMPTY_FIN, shareholding: EMPTY_SH, corporateActions: [], isLoading: false, error: null });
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
              corporateActions: [],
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
        // Last finite number in an array — sparse/illiquid names (often BSE) can have
        // trailing null entries in close/volume/high/low, which crashed the transform.
        const lastNum = (arr: any): number | null => {
          if (!Array.isArray(arr)) return null;
          for (let i = arr.length - 1; i >= 0; i--) {
            const n = Number(arr[i]);
            if (arr[i] != null && Number.isFinite(n)) return n;
          }
          return null;
        };
        const finiteVals = (arr: any): number[] =>
          (Array.isArray(arr) ? arr : []).map(Number).filter((n) => Number.isFinite(n));

        const currentPrice = lastNum(result.close) ?? 0;
        const prevPrice =
          (Array.isArray(result.close) && result.close.length > 1
            ? lastNum(result.close.slice(0, -1))
            : null) ?? currentPrice;
        const change = currentPrice - prevPrice;
        const changePercent = prevPrice > 0 ? (change / prevPrice) * 100 : 0;
        
        const newStockData = {
          ticker: result.symbol || ticker,
          name: result.company_name || ticker,
          sector: result.sector || "Unknown",
          price: currentPrice,
          change: change,
          changePercent: changePercent,
          volume: (() => { const v = lastNum(result.volume); return v != null ? v.toLocaleString() : "0"; })(),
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
          beta: result.beta != null ? result.beta : "-",   // DCF blended beta (company_betas)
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
          high52Week: (() => { const xs = finiteVals((result.high || []).slice(-250)); return xs.length ? Math.max(...xs) : currentPrice; })(),
          low52Week: (() => { const xs = finiteVals((result.low || []).slice(-250)); return xs.length ? Math.min(...xs) : currentPrice; })(),
          dayHigh: lastNum(result.high) ?? currentPrice,
          dayLow: lastNum(result.low) ?? currentPrice,
          open: lastNum(result.open) ?? currentPrice,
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
        // Most recent POSITIVE annual EPS published as of a date. Used as a P/E
        // fallback when the reported EPS turned negative (a loss year), so the P/E
        // line keeps a meaningful value instead of collapsing to 0.
        const lastPositiveEpsAsOf = (dateStr: string): number => {
          let v = 0;
          for (const e of earningsSeries) {
            if (String(e.date) <= dateStr) { const n = Number(e.eps) || 0; if (n > 0) v = n; }
            else break;
          }
          return v;
        };

        const newPriceHistory = [];
        if (result.dates && result.dates.length > 0) {
            for (let i = 0; i < result.dates.length; i++) {
                const eps = epsAsOf(result.dates[i]);
                // Split/bonus-adjusted close so the trend line and P/E aren't distorted by corporate actions.
                const rawClose = result.close?.[i];
                const px = result.adjclose && result.adjclose[i] != null ? result.adjclose[i] : rawClose;
                // P/E: use reported EPS when positive; if the reported EPS is negative
                // (loss year) fall back to the last positive EPS and flag it, so the
                // chart can dash that stretch and explain it on hover. null = no P/E yet.
                let peVal: number | null = null;
                let peFallback = false;
                let epsForPe: number | undefined = undefined;
                if (px != null && Number.isFinite(px)) {
                  if (eps > 0) {
                    peVal = px / eps;
                  } else {
                    const posEps = lastPositiveEpsAsOf(result.dates[i]);
                    if (posEps > 0) { peVal = px / posEps; peFallback = true; epsForPe = parseFloat(posEps.toFixed(2)); }
                  }
                }
                // Per-date adjustment ratio: close is already split/bonus-adjusted but
                // OHL are raw Bhavcopy. Scale OHL by (adjClose / rawClose) so every
                // candle is on the SAME basis (ratio = 0.5 for a 1:1 bonus pre-record-date,
                // 0.2 for a 5:1 split, 1.0 when no action / post-action). Never blanket.
                const adjRatio = (result.adjclose && result.adjclose[i] != null && rawClose)
                    ? result.adjclose[i] / rawClose
                    : 1;
                const adj = (v: number | null | undefined) =>
                    v != null ? parseFloat((v * adjRatio).toFixed(2)) : null;
                newPriceHistory.push({
                    date: result.dates[i], // Full YYYY-MM-DD date
                    price: px,
                    open: adj(result.open?.[i]),
                    high: adj(result.high?.[i]),
                    low: adj(result.low?.[i]),
                    volume: result.volume?.[i] ?? null,
                    eps: eps,                                  // reported EPS (may be negative)
                    pe: peVal != null ? parseFloat(peVal.toFixed(1)) : null,
                    peFallback,                                // true → pe computed from last positive EPS
                    epsForPe,                                  // the positive EPS used when peFallback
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

        // Corporate actions (splits / bonuses) for chart markers — date + readable label.
        const corporateActions = Array.isArray(result.splits)
          ? result.splits
              .filter((s: any) => s && s.date)
              .map((s: any) => ({
                date: String(s.date).slice(0, 10),
                type: s.type || "split",
                label: s.label || s.remarks || "Corporate action",
                ratio: s.ratio,
              }))
          : [];

        if (isMounted) {
          setData({
            stockData: newStockData as any,
            priceHistory: newPriceHistory,
            financialData: newFinData,
            shareholding: Array.isArray(result.shareholding) ? result.shareholding : EMPTY_SH,
            corporateActions,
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
