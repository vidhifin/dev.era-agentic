const fs = require('fs');
const path = require('path');

const filePath = path.join(__dirname, 'app', 'page.tsx');
let content = fs.readFileSync(filePath, 'utf8');

// 1. Headline sizing
content = content.replace(
  'className="text-4xl font-bold leading-tight tracking-tight text-foreground sm:text-5xl lg:text-6xl xl:text-7xl text-balance"',
  'className="text-3xl font-bold leading-tight tracking-tight text-foreground sm:text-5xl lg:text-6xl xl:text-7xl text-balance"'
);

// 2. Stats Grid
content = content.replace(
  '                <div className="grid grid-cols-3 gap-4">',
  '                <div className="grid grid-cols-3 gap-2 sm:gap-4">'
);
content = content.replace(
  /className="group rounded-xl bg-secondary\/30 p-4 text-center transition-all hover:bg-secondary\/50"/g,
  'className="group rounded-xl bg-secondary/30 p-2 sm:p-4 text-center transition-all hover:bg-secondary/50"'
);
content = content.replace(
  /<p className="text-2xl font-bold text-foreground">/g,
  '<p className="text-lg sm:text-2xl font-bold text-foreground">'
);
content = content.replace(
  /<p className="text-xs text-muted-foreground">\{stat\.label\}<\/p>/g,
  '<p className="text-[10px] sm:text-xs text-muted-foreground">{stat.label}</p>'
);

// 3. Floating notification cards (hide on mobile)
content = content.replace(
  'className="absolute -right-4 top-8 sm:-right-8"',
  'className="hidden md:block absolute -right-4 top-8 sm:-right-8"'
);
content = content.replace(
  'className="absolute -left-4 bottom-24 sm:-left-8"',
  'className="hidden md:block absolute -left-4 bottom-24 sm:-left-8"'
);
content = content.replace(
  'className="absolute -bottom-4 left-1/2 -translate-x-1/2"',
  'className="hidden md:block absolute -bottom-4 left-1/2 -translate-x-1/2"'
);

// 4. Comparison Section Headers
content = content.replace(
  '<div className="p-6 text-center border-r border-border/30">',
  '<div className="p-4 sm:p-6 text-center border-r border-border/30">'
);
content = content.replace(
  '<h3 className="text-lg font-semibold text-muted-foreground">Traditional Research</h3>',
  '<h3 className="text-sm sm:text-lg font-semibold text-muted-foreground">Traditional Research</h3>'
);
content = content.replace(
  '<div className="p-6 text-center bg-primary/10">',
  '<div className="p-4 sm:p-6 text-center bg-primary/10">'
);
content = content.replace(
  '<h3 className="text-lg font-semibold text-primary">ERA AI</h3>',
  '<h3 className="text-sm sm:text-lg font-semibold text-primary">ERA AI</h3>'
);

// 5. Comparison Section Rows
content = content.replace(
  '<div className="flex items-center justify-center gap-3 p-5 border-r border-border/30">',
  '<div className="flex items-center justify-center gap-2 sm:gap-3 p-3 sm:p-5 border-r border-border/30 text-center sm:text-left text-xs sm:text-base">'
);
content = content.replace(
  '<XCircle className="h-5 w-5 shrink-0 text-destructive/70" />',
  '<XCircle className="hidden sm:block h-5 w-5 shrink-0 text-destructive/70" />'
);
content = content.replace(
  '<div className="flex items-center justify-center gap-3 p-5 bg-primary/5">',
  '<div className="flex items-center justify-center gap-2 sm:gap-3 p-3 sm:p-5 bg-primary/5 text-center sm:text-left text-xs sm:text-base">'
);
content = content.replace(
  '<CheckCircle2 className="h-5 w-5 shrink-0 text-primary" />',
  '<CheckCircle2 className="hidden sm:block h-5 w-5 shrink-0 text-primary" />'
);

fs.writeFileSync(filePath, content);
console.log("Updated landing page responsiveness!");
