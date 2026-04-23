import QueryBuilder from '../../components/QueryBuilder.jsx';

export const metadata = {
  title: 'Query Builder | BharatWealth',
  description: 'Natural language stock screener for Indian markets. Filter by ROCE, ROE, PE, Revenue CAGR, D/E and 20+ more metrics.',
};

export default function QueryBuilderPage() {
  return (
    <div style={{
      minHeight: '100vh',
      background: 'linear-gradient(135deg, #0a0f1e 0%, #0d1535 50%, #0a0f1e 100%)',
      padding: '24px 28px',
      fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, sans-serif",
      color: '#f1f5f9',
    }}>
      <QueryBuilder />
    </div>
  );
}
