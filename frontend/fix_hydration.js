const fs = require('fs');
const path = require('path');

const filePath = path.join(__dirname, 'app', 'page.tsx');
let content = fs.readFileSync(filePath, 'utf8');

// 1. Fix FloatingParticles Hydration
const oldFloatingParticles = `// Floating Particles Component
function FloatingParticles() {
  const particles = Array.from({ length: 20 }, (_, i) => ({
    id: i,
    size: Math.random() * 4 + 2,
    left: \`\${Math.random() * 100}%\`,
    delay: Math.random() * 5,
    duration: Math.random() * 10 + 15,
  }));

  return (`;

const newFloatingParticles = `// Floating Particles Component
function FloatingParticles() {
  const [particles, setParticles] = useState<any[]>([]);

  useEffect(() => {
    setParticles(
      Array.from({ length: 20 }, (_, i) => ({
        id: i,
        size: Math.random() * 4 + 2,
        left: \`\${Math.random() * 100}%\`,
        delay: Math.random() * 5,
        duration: Math.random() * 10 + 15,
      }))
    );
  }, []);

  if (particles.length === 0) return null;

  return (`;

content = content.replace(oldFloatingParticles, newFloatingParticles);

// 2. Add overflow-x-hidden to <main>
content = content.replace(
  '<main className="min-h-screen bg-background">',
  '<main className="min-h-screen bg-background overflow-x-hidden">'
);

// 3. Remove overflow-hidden from HeroVisual wrapper
content = content.replace(
  'className="relative mx-auto w-full max-w-lg lg:max-w-none overflow-hidden sm:overflow-visible"',
  'className="relative mx-auto w-full max-w-lg lg:max-w-none"'
);

// 4. Restore floating cards on mobile
content = content.replace(
  'className="hidden md:block absolute -right-4 top-8 sm:-right-8"',
  'className="absolute -right-4 top-8 sm:-right-8"'
);
content = content.replace(
  'className="hidden md:block absolute -left-4 bottom-24 sm:-left-8"',
  'className="absolute -left-4 bottom-24 sm:-left-8"'
);
content = content.replace(
  'className="hidden md:block absolute -bottom-4 left-1/2 -translate-x-1/2"',
  'className="absolute -bottom-4 left-1/2 -translate-x-1/2"'
);

fs.writeFileSync(filePath, content);
console.log("Hydration and overflow issues fixed!");
