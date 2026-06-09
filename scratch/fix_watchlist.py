import os

filepath = 'frontend/components/watchlist-view.tsx'
with open(filepath, 'r', encoding='utf-8') as f:
    code = f.read()

idx = code.find('  return (\n    <div className="space-y-2">')
if idx == -1:
    print("Could not find return statement!")
    exit(1)

new_return = '''  return (
    <motion.div 
      initial={{ opacity: 0, y: 10 }} 
      animate={{ opacity: 1, y: 0 }} 
      transition={{ duration: 0.4, ease: "easeOut" }}
      className="space-y-6"
    >
      {error && (
        <motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive shadow-sm">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" />
          <p className="font-medium">{error}</p>
        </motion.div>
      )}

      {/* Premium Glassmorphic Toolbar */}
      <div className="sticky top-0 z-20 -mx-4 px-4 sm:mx-0 sm:px-0 py-3 bg-background/80 backdrop-blur-2xl border-b border-border/40 shadow-sm">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          
          <div className="flex flex-wrap items-center gap-2">
            {loadingLists ? (
              <div className="flex items-center gap-2 px-3 py-1.5 text-sm text-muted-foreground bg-secondary/20 rounded-full animate-pulse">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading your lists…
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2 p-1 bg-secondary/30 rounded-full border border-border/40">
                {sortedLists.map((w) => (
                  <div 
                    key={w.id} 
                    className={cn(
                      "group relative flex items-center gap-2 rounded-full px-4 py-1.5 text-sm font-medium cursor-pointer transition-all duration-300",
                      w.id === activeId 
                        ? "bg-background shadow-sm text-primary ring-1 ring-border/50" 
                        : "text-muted-foreground hover:text-foreground hover:bg-background/50"
                    )}
                    onClick={() => setActiveId(w.id)}
                  >
                    {w.id === activeId && (
                      <motion.div layoutId="activeTab" className="absolute inset-0 bg-background rounded-full shadow-sm ring-1 ring-border/50" style={{ zIndex: -1 }} transition={{ type: "spring", bounce: 0.2, duration: 0.6 }} />
                    )}
                    
                    <button onClick={(e) => { e.stopPropagation(); setDefault(w); }}
                      title={w.is_default ? "Default watchlist" : "Set as default"}
                      className={cn("transition-all hover:scale-110", w.is_default ? "text-amber-500 drop-shadow-[0_0_8px_rgba(245,158,11,0.5)]" : "opacity-0 group-hover:opacity-60 hover:!opacity-100 hover:text-amber-400")}>
                      <Star className={cn("h-3.5 w-3.5", w.is_default && "fill-amber-500")} />
                    </button>
                    
                    <span className="relative z-10">{w.name}</span>
                    
                    <div className="flex items-center gap-1 ml-1 opacity-0 group-hover:opacity-100 transition-opacity">
                      <button onClick={(e) => { e.stopPropagation(); renameList(w); }} className="text-muted-foreground hover:text-primary transition-colors" title="Rename"><Pencil className="h-3 w-3" /></button>
                      <button onClick={(e) => { e.stopPropagation(); deleteList(w); }} className="text-muted-foreground hover:text-destructive transition-colors" title="Delete"><Trash2 className="h-3 w-3" /></button>
                    </div>
                  </div>
                ))}
                
                {!loadingLists && lists.length < MAX_WATCHLISTS && (
                  <div className="flex items-center gap-1 pl-2 pr-1 py-0.5">
                    <input 
                      value={newName} 
                      onChange={(e) => setNewName(e.target.value)} 
                      onKeyDown={(e) => e.key === "Enter" && createList()}
                      placeholder="New list…" 
                      className="w-24 sm:w-32 rounded-full bg-background/50 px-3 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition-all placeholder:text-muted-foreground/60" 
                    />
                    <button onClick={createList} disabled={!newName.trim() || busy} className="rounded-full bg-primary text-primary-foreground p-1.5 disabled:opacity-50 hover:bg-primary/90 transition-colors shadow-sm">
                      <Plus className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          {activeId && (
            <div className="flex items-center gap-2.5 ml-auto w-full lg:w-auto overflow-x-auto pb-1 lg:pb-0">
              <div className="flex-1 sm:min-w-[240px]">
                <SymbolSearch onSelect={(sym) => addStock(sym)} placeholder="Search to add stock…" />
              </div>
              
              <Popover open={filterOpen} onOpenChange={setFilterOpen}>
                <PopoverTrigger asChild>
                  <button className={cn(
                    "flex items-center gap-2 rounded-full border px-4 py-2 text-sm font-medium transition-all shadow-sm shrink-0",
                    activeFilters 
                      ? "border-primary/40 bg-primary/10 text-primary ring-1 ring-primary/20" 
                      : "border-border/60 bg-background hover:bg-secondary/40 hover:border-border"
                  )}>
                    <Filter className="h-4 w-4" /> 
                    <span className="hidden sm:inline">Filter</span>
                    {activeFilters > 0 && <span className="flex h-5 w-5 items-center justify-center rounded-full bg-primary text-[10px] font-bold text-primary-foreground">{activeFilters}</span>}
                  </button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-80 p-0 rounded-xl border-border/60 shadow-xl overflow-hidden backdrop-blur-xl bg-background/95">
                  <div className="flex items-center justify-between border-b border-border/40 bg-secondary/20 px-5 py-3">
                    <span className="text-xs font-bold uppercase tracking-widest text-muted-foreground">Filter Metrics</span>
                    <button onClick={clearFilters} className="text-xs font-semibold text-primary hover:text-primary/80 transition-colors">Clear all</button>
                  </div>
                  <div className="max-h-[60vh] space-y-4 overflow-y-auto p-5 custom-scrollbar">
                    {COLS.map((c) => (
                      <div key={c.key} className="space-y-1.5">
                        <label className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1">
                          {c.label} {c.suffix && <span className="lowercase font-normal opacity-70">({c.suffix})</span>}
                        </label>
                        <div className="grid grid-cols-2 gap-3">
                          <div className="relative">
                            <input type="number" inputMode="decimal" placeholder="Min" value={filters[c.key as string]?.min ?? ""}
                              onChange={(e) => setFilter(c.key as string, "min", e.target.value)}
                              className="w-full rounded-lg border border-border/60 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition-all placeholder:text-muted-foreground/50" />
                          </div>
                          <div className="relative">
                            <input type="number" inputMode="decimal" placeholder="Max" value={filters[c.key as string]?.max ?? ""}
                              onChange={(e) => setFilter(c.key as string, "max", e.target.value)}
                              className="w-full rounded-lg border border-border/60 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition-all placeholder:text-muted-foreground/50" />
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </PopoverContent>
              </Popover>

              <button onClick={exportCsv} disabled={!filteredStocks.length}
                className="flex shrink-0 items-center gap-2 rounded-full border border-border/60 bg-background px-4 py-2 text-sm font-medium shadow-sm transition-all hover:bg-secondary/40 hover:border-border disabled:opacity-50 disabled:hover:bg-background">
                <Download className="h-4 w-4" /> <span className="hidden sm:inline">Export</span>
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Main Content Area */}
      <AnimatePresence mode="wait">
        {!loadingLists && lists.length === 0 ? (
          <motion.div 
            key="empty-lists"
            initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }}
            className="flex flex-col items-center justify-center py-24 text-center"
          >
            <div className="relative mb-6">
              <div className="absolute inset-0 rounded-full bg-primary/20 blur-2xl" />
              <div className="relative flex h-20 w-20 items-center justify-center rounded-2xl bg-gradient-to-br from-primary/20 to-primary/5 border border-primary/20 shadow-inner">
                <Star className="h-10 w-10 text-primary" />
              </div>
            </div>
            <h3 className="text-2xl font-bold tracking-tight text-foreground">No watchlists yet</h3>
            <p className="mt-2 text-muted-foreground max-w-sm">Create your first watchlist above to start tracking your favorite stocks and monitoring their metrics in real-time.</p>
          </motion.div>
        ) : activeId ? (
          loadingStocks ? (
            <motion.div key="loading" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="flex flex-col items-center justify-center py-24 text-muted-foreground">
              <div className="relative flex h-16 w-16 items-center justify-center">
                <div className="absolute inset-0 rounded-full border-4 border-primary/20" />
                <div className="absolute inset-0 rounded-full border-4 border-primary border-t-transparent animate-spin" />
              </div>
              <p className="mt-4 font-medium animate-pulse">Crunching market data…</p>
            </motion.div>
          ) : stocks.length === 0 ? (
            <motion.div key="empty-stocks" initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} className="flex flex-col items-center justify-center py-24 text-center">
              <div className="relative mb-6">
                <div className="absolute inset-0 rounded-full bg-blue-500/10 blur-xl" />
                <div className="relative flex h-20 w-20 items-center justify-center rounded-2xl bg-secondary/50 border border-border shadow-sm">
                  <Activity className="h-10 w-10 text-muted-foreground" />
                </div>
              </div>
              <h3 className="text-xl font-bold tracking-tight">Your watchlist is empty</h3>
              <p className="mt-2 text-muted-foreground">Use the search bar above to add companies and start tracking their performance.</p>
            </motion.div>
          ) : filteredStocks.length === 0 ? (
            <motion.div key="no-match" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="flex flex-col items-center justify-center py-24 text-center">
              <Filter className="mb-4 h-12 w-12 text-muted-foreground/30" />
              <h3 className="text-lg font-semibold">No stocks match your filters</h3>
              <button onClick={clearFilters} className="mt-4 rounded-full bg-secondary px-6 py-2 text-sm font-medium hover:bg-secondary/80 transition-colors">
                Clear all filters
              </button>
            </motion.div>
          ) : (
            <motion.div key="table" initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="rounded-2xl border border-border/50 bg-background/50 backdrop-blur-sm shadow-sm overflow-hidden">
              <div className="overflow-x-auto custom-scrollbar">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border/50 bg-secondary/30">
                      <th className="px-4 py-3.5 text-center w-12 text-[10px] font-bold uppercase tracking-wider text-muted-foreground">#</th>
                      <th className="px-4 py-3.5 text-left text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                        <button onClick={() => handleSort("symbol")} className="group inline-flex items-center gap-1.5 hover:text-foreground transition-colors">
                          Company
                          <span className={cn("flex h-4 w-4 items-center justify-center rounded bg-background/50 transition-colors group-hover:bg-background", sortKey === "symbol" && "bg-primary/10 text-primary")}>
                            {sortKey === "symbol" ? (sortDir === "asc" ? "▲" : "▼") : "↕"}
                          </span>
                        </button>
                      </th>
                      {COLS.map((c) => (
                        <th key={c.key} className="px-4 py-3.5 text-right whitespace-nowrap text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                          <button onClick={() => handleSort(c.key)} className="group inline-flex items-center justify-end gap-1.5 hover:text-foreground transition-colors w-full">
                            {c.label}
                            <span className={cn("flex h-4 w-4 items-center justify-center rounded bg-background/50 transition-colors group-hover:bg-background", sortKey === c.key && "bg-primary/10 text-primary")}>
                              {sortKey === c.key ? (sortDir === "asc" ? "▲" : "▼") : "↕"}
                            </span>
                          </button>
                        </th>
                      ))}
                      <th className="px-4 py-3.5 w-12"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/20">
                    <AnimatePresence>
                      {sortedStocks.map((s, i) => (
                        <motion.tr 
                          key={s.symbol}
                          initial={{ opacity: 0, x: -10 }}
                          animate={{ opacity: 1, x: 0 }}
                          exit={{ opacity: 0, x: 10 }}
                          transition={{ duration: 0.2, delay: Math.min(i * 0.03, 0.3) }}
                          className="group bg-background hover:bg-primary/[0.03] transition-colors"
                        >
                          <td className="px-4 py-3 text-center text-xs text-muted-foreground tabular-nums font-mono">{i + 1}</td>
                          <td className="px-4 py-3">
                            <div className="flex flex-col">
                              <Link href={`/dashboard?ticker=${encodeURIComponent(s.symbol)}`} className="font-bold text-foreground hover:text-primary transition-colors flex items-center gap-2 group/link">
                                {s.symbol}
                                <ArrowRight className="h-3 w-3 opacity-0 -translate-x-2 transition-all group-hover/link:opacity-100 group-hover/link:translate-x-0 text-primary" />
                              </Link>
                              <span className="text-[11px] text-muted-foreground line-clamp-1 max-w-[180px]" title={s.name}>{s.name || "Unknown Company"}</span>
                            </div>
                          </td>
                          {COLS.map((c) => {
                            const v = s[c.key];
                            const isPositive = typeof v === "number" && v > 0;
                            const isNegative = typeof v === "number" && v < 0;
                            
                            return (
                              <td key={c.key} className="px-4 py-3 text-right whitespace-nowrap">
                                {c.signed && typeof v === "number" ? (
                                  <div className={cn(
                                    "inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-mono text-xs font-semibold",
                                    isPositive ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" : 
                                    isNegative ? "bg-rose-500/10 text-rose-600 dark:text-rose-400" : 
                                    "bg-secondary text-muted-foreground"
                                  )}>
                                    {isPositive ? <TrendingUp className="h-3 w-3" /> : isNegative ? <TrendingDown className="h-3 w-3" /> : null}
                                    {isPositive ? "+" : ""}{num(v, c.suffix)}
                                  </div>
                                ) : (
                                  <span className="font-mono text-[13px] font-medium text-foreground/90 tabular-nums">
                                    {num(v, c.suffix)}
                                  </span>
                                )}
                              </td>
                            );
                          })}
                          <td className="px-4 py-3 text-right">
                            <button 
                              onClick={() => removeStock(s.symbol)} 
                              className="flex h-7 w-7 items-center justify-center rounded-full bg-background border border-border/50 text-muted-foreground opacity-0 shadow-sm transition-all hover:border-destructive/50 hover:bg-destructive/10 hover:text-destructive group-hover:opacity-100 focus:opacity-100" 
                              title="Remove from watchlist"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </td>
                        </motion.tr>
                      ))}
                    </AnimatePresence>
                  </tbody>
                </table>
              </div>
            </motion.div>
          )
        ) : null}
      </AnimatePresence>
    </motion.div>
  );
}
'''

with open(filepath, 'w', encoding='utf-8') as f:
    f.write(code[:idx] + new_return)
print("Updated successfully!")
