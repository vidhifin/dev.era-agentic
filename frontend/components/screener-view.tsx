"use client";

import { useState } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Search, SlidersHorizontal, Download, TrendingUp, TrendingDown } from "lucide-react";

const screenerData = [
  { ticker: "RELIANCE", name: "Reliance Industries", sector: "Oil & Gas", price: 2847.35, pe: 28.4, roe: 9.2, marketCap: "19.25L Cr", change: 1.5 },
  { ticker: "TCS", name: "Tata Consultancy", sector: "IT", price: 4125.50, pe: 32.1, roe: 48.2, marketCap: "14.92L Cr", change: 1.2 },
  { ticker: "HDFCBANK", name: "HDFC Bank", sector: "Banking", price: 1678.90, pe: 19.8, roe: 16.4, marketCap: "12.80L Cr", change: -0.8 },
  { ticker: "INFY", name: "Infosys", sector: "IT", price: 1892.30, pe: 28.5, roe: 32.1, marketCap: "7.85L Cr", change: 0.5 },
  { ticker: "ICICIBANK", name: "ICICI Bank", sector: "Banking", price: 1245.60, pe: 18.2, roe: 18.5, marketCap: "8.72L Cr", change: 2.1 },
  { ticker: "HINDUNILVR", name: "Hindustan Unilever", sector: "FMCG", price: 2456.80, pe: 58.2, roe: 22.4, marketCap: "5.77L Cr", change: -0.3 },
  { ticker: "BHARTIARTL", name: "Bharti Airtel", sector: "Telecom", price: 1567.80, pe: 75.2, roe: 8.5, marketCap: "9.32L Cr", change: 0.8 },
  { ticker: "ITC", name: "ITC Ltd", sector: "FMCG", price: 478.25, pe: 28.9, roe: 28.5, marketCap: "5.96L Cr", change: 1.1 },
  { ticker: "KOTAKBANK", name: "Kotak Mahindra Bank", sector: "Banking", price: 1825.40, pe: 22.1, roe: 13.8, marketCap: "3.63L Cr", change: -1.2 },
  { ticker: "LT", name: "Larsen & Toubro", sector: "Infrastructure", price: 3425.60, pe: 35.2, roe: 14.2, marketCap: "4.71L Cr", change: 2.5 },
];

export function ScreenerView() {
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState("marketCap");

  const filteredData = screenerData.filter(
    (stock) =>
      stock.ticker.toLowerCase().includes(searchQuery.toLowerCase()) ||
      stock.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      stock.sector.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold">Stock Screener</h1>
          <p className="text-sm text-muted-foreground">
            Filter and discover stocks based on fundamentals
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" className="gap-2">
            <SlidersHorizontal className="h-4 w-4" />
            Filters
          </Button>
          <Button variant="outline" size="sm" className="gap-2">
            <Download className="h-4 w-4" />
            Export
          </Button>
        </div>
      </div>

      {/* Search & Sort */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search by ticker, name, or sector..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="pl-9 bg-secondary/50 border-border/50"
          />
        </div>
        <Select value={sortBy} onValueChange={setSortBy}>
          <SelectTrigger className="w-[180px] bg-secondary/50 border-border/50">
            <SelectValue placeholder="Sort by" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="marketCap">Market Cap</SelectItem>
            <SelectItem value="pe">P/E Ratio</SelectItem>
            <SelectItem value="roe">ROE</SelectItem>
            <SelectItem value="change">Daily Change</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {/* Results */}
      <div className="glass-card rounded-xl overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow className="border-border/50 hover:bg-transparent">
              <TableHead className="font-semibold text-foreground">Stock</TableHead>
              <TableHead className="font-semibold text-foreground">Sector</TableHead>
              <TableHead className="text-right font-semibold text-foreground">Price</TableHead>
              <TableHead className="text-right font-semibold text-foreground">Change</TableHead>
              <TableHead className="text-right font-semibold text-foreground">P/E</TableHead>
              <TableHead className="text-right font-semibold text-foreground">ROE %</TableHead>
              <TableHead className="text-right font-semibold text-foreground">Market Cap</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredData.map((stock, index) => (
              <TableRow
                key={stock.ticker}
                className={cn(
                  "border-border/30 cursor-pointer transition-colors hover:bg-primary/5",
                  index % 2 === 0 ? "bg-secondary/10" : ""
                )}
              >
                <TableCell>
                  <Link href={`/?ticker=${stock.ticker}`} className="flex items-center gap-3">
                    <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary font-semibold text-xs">
                      {stock.ticker.slice(0, 2)}
                    </div>
                    <div>
                      <p className="font-semibold">{stock.ticker}</p>
                      <p className="text-xs text-muted-foreground truncate max-w-[120px]">
                        {stock.name}
                      </p>
                    </div>
                  </Link>
                </TableCell>
                <TableCell>
                  <Badge variant="outline" className="border-border/50 text-xs">
                    {stock.sector}
                  </Badge>
                </TableCell>
                <TableCell className="text-right font-mono">
                  ₹{stock.price.toLocaleString("en-IN")}
                </TableCell>
                <TableCell className="text-right">
                  <span
                    className={cn(
                      "flex items-center justify-end gap-1 font-mono text-sm",
                      stock.change >= 0 ? "text-primary" : "text-destructive"
                    )}
                  >
                    {stock.change >= 0 ? (
                      <TrendingUp className="h-3 w-3" />
                    ) : (
                      <TrendingDown className="h-3 w-3" />
                    )}
                    {stock.change >= 0 ? "+" : ""}{stock.change}%
                  </span>
                </TableCell>
                <TableCell className="text-right font-mono">{stock.pe}</TableCell>
                <TableCell className="text-right font-mono">{stock.roe}%</TableCell>
                <TableCell className="text-right font-mono">₹{stock.marketCap}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
