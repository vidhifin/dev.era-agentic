import duckdb
con = duckdb.connect(r"C:\Users\Keerti A M\Documents\era-agentic\era-agentic\era_docs.duckdb", read_only=True)
print(con.sql("SELECT DISTINCT doc_type, COUNT(*) as count FROM doc_registry GROUP BY doc_type").fetchall())
