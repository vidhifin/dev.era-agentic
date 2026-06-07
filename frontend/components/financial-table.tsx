"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { TrendingUp, TrendingDown } from "lucide-react";

const formatCurrency = (value: number) => {
  if (value >= 100000) {
    return `₹${(value / 100000).toFixed(2)}L Cr`;
  } else if (value >= 1000) {
    return `₹${(value / 1000).toFixed(2)}K Cr`;
  }
  return `₹${value} Cr`;
};

export function FinancialTable({ data: propsData }: { data?: any }) {
  const [activeTab, setActiveTab] = useState<"annual" | "quarterly">("annual");
  
  const sourceData = propsData || { annual: [], quarterly: [] };
  const data = (activeTab === "annual" ? sourceData.annual : sourceData.quarterly) || [];
  const periodKey = activeTab === "annual" ? "year" : "quarter";

  // Only show Cash Flow / Total Debt when at least one row actually has a value
  // (otherwise the column is all zeros / blanks — hide it).
  const hasValue = (key: string) =>
    data.some((r: any) => r?.[key] != null && Number(r[key]) !== 0);
  const showEbitda = hasValue("ebitda");
  const showCashFlow = hasValue("cashFlow");
  const showDebt = hasValue("debt");

  return (
    <div className="glass-card rounded-xl p-6 animate-fade-in-delay-2">
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-lg font-semibold">Financial Results</h3>
          <p className="text-sm text-muted-foreground">
            Comprehensive P&L and Balance Sheet data
          </p>
        </div>
        
        <div className="flex gap-1 rounded-lg bg-secondary/50 p-1">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setActiveTab("annual")}
            className={cn(
              "h-8 px-4 text-xs font-medium",
              activeTab === "annual"
                ? "bg-primary/20 text-primary"
                : "text-muted-foreground"
            )}
          >
            Annual
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setActiveTab("quarterly")}
            className={cn(
              "h-8 px-4 text-xs font-medium",
              activeTab === "quarterly"
                ? "bg-primary/20 text-primary"
                : "text-muted-foreground"
            )}
          >
            Quarterly
          </Button>
        </div>
      </div>

      <div className="relative overflow-x-auto rounded-lg border border-border/50">
        <Table>
          <TableHeader>
            <TableRow className="border-border/50 hover:bg-transparent">
              <TableHead className="sticky left-0 bg-secondary/30 font-semibold text-foreground">
                {activeTab === "annual" ? "Fiscal Year" : "Quarter"}
              </TableHead>
              <TableHead className="text-right font-semibold text-foreground">
                Revenue
              </TableHead>
              {showEbitda && (
                <TableHead className="text-right font-semibold text-foreground">
                  EBITDA
                </TableHead>
              )}
              <TableHead className="text-right font-semibold text-foreground">
                Net Profit
              </TableHead>
              {showCashFlow && (
                <TableHead className="text-right font-semibold text-foreground">
                  Cash Flow
                </TableHead>
              )}
              {showDebt && (
                <TableHead className="text-right font-semibold text-foreground">
                  Total Debt
                </TableHead>
              )}
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.map((row: any, index: number) => {
              const prevRow = data[index + 1];
              const revenueGrowth = prevRow
                ? ((row.revenue - prevRow.revenue) / prevRow.revenue) * 100
                : null;
              const profitGrowth = prevRow
                ? ((row.netProfit - prevRow.netProfit) / prevRow.netProfit) * 100
                : null;

              return (
                <TableRow
                  key={row[periodKey as keyof typeof row]}
                  className={cn(
                    "border-border/30 transition-colors",
                    index % 2 === 0 ? "bg-secondary/10" : "bg-transparent"
                  )}
                >
                  <TableCell className="sticky left-0 bg-inherit font-medium">
                    {row[periodKey as keyof typeof row]}
                  </TableCell>
                  <TableCell className="text-right font-mono">
                    <div className="flex items-center justify-end gap-2">
                      {formatCurrency(row.revenue)}
                      {revenueGrowth !== null && (
                        <span
                          className={cn(
                            "flex items-center text-xs",
                            revenueGrowth >= 0 ? "text-primary" : "text-destructive"
                          )}
                        >
                          {revenueGrowth >= 0 ? (
                            <TrendingUp className="h-3 w-3" />
                          ) : (
                            <TrendingDown className="h-3 w-3" />
                          )}
                        </span>
                      )}
                    </div>
                  </TableCell>
                  {showEbitda && (
                    <TableCell className="text-right font-mono">
                      {formatCurrency(row.ebitda)}
                    </TableCell>
                  )}
                  <TableCell className="text-right font-mono">
                    <div className="flex items-center justify-end gap-2">
                      {formatCurrency(row.netProfit)}
                      {profitGrowth !== null && (
                        <span
                          className={cn(
                            "flex items-center text-xs",
                            profitGrowth >= 0 ? "text-primary" : "text-destructive"
                          )}
                        >
                          {profitGrowth >= 0 ? (
                            <TrendingUp className="h-3 w-3" />
                          ) : (
                            <TrendingDown className="h-3 w-3" />
                          )}
                        </span>
                      )}
                    </div>
                  </TableCell>
                  {showCashFlow && (
                    <TableCell className="text-right font-mono">
                      {formatCurrency(row.cashFlow)}
                    </TableCell>
                  )}
                  {showDebt && (
                    <TableCell className="text-right font-mono text-destructive/80">
                      {formatCurrency(row.debt)}
                    </TableCell>
                  )}
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
