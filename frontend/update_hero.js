const fs = require('fs');
const path = require('path');

const filePath = path.join(__dirname, 'app', 'page.tsx');
let content = fs.readFileSync(filePath, 'utf8');

// 1. Dashboard card padding
content = content.replace(
  'className="glass glow-purple relative rounded-3xl p-6 overflow-hidden"',
  'className="glass glow-purple relative rounded-3xl p-4 sm:p-6 overflow-hidden w-full"'
);

// 2. Dashboard Header to flex-col on mobile
content = content.replace(
  'className="relative mb-6 flex items-center justify-between"',
  'className="relative mb-6 flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between sm:gap-0"'
);

// 3. Header text sizing
content = content.replace(
  '<span className="text-3xl font-bold text-foreground">$2,847,293</span>',
  '<span className="text-2xl sm:text-3xl font-bold text-foreground">$2,847,293</span>'
);

// 4. Hero Visual max-w
content = content.replace(
  'className="relative mx-auto max-w-lg lg:max-w-none"',
  'className="relative mx-auto w-full max-w-lg lg:max-w-none overflow-hidden sm:overflow-visible"'
);

// 5. Hide the glow on mobile if it causes overflow (although absolute behind should be fine)
content = content.replace(
  'className="absolute -inset-4 rounded-3xl bg-gradient-to-r from-primary/30 via-accent/20 to-chart-3/30 blur-2xl"',
  'className="absolute -inset-2 sm:-inset-4 rounded-3xl bg-gradient-to-r from-primary/30 via-accent/20 to-chart-3/30 blur-xl sm:blur-2xl"'
);

// 6. Ticker padding
content = content.replace(
  'className="mb-4 overflow-hidden rounded-xl bg-secondary/30 py-3"',
  'className="mb-4 overflow-hidden rounded-xl bg-secondary/30 py-2 sm:py-3 w-full"'
);

fs.writeFileSync(filePath, content);
console.log("Applied further hero responsiveness fixes!");
