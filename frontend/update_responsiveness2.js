const fs = require('fs');
const path = require('path');

const filePath = path.join(__dirname, 'app', 'page.tsx');
let content = fs.readFileSync(filePath, 'utf8');

// Use global regex for Comparison Section Rows
content = content.replace(
  /<div className="flex items-center justify-center gap-3 p-5 border-r border-border\/30">/g,
  '<div className="flex items-center justify-center gap-2 sm:gap-3 p-3 sm:p-5 border-r border-border/30 text-center sm:text-left text-xs sm:text-base">'
);
content = content.replace(
  /<XCircle className="h-5 w-5 shrink-0 text-destructive\/70" \/>/g,
  '<XCircle className="hidden sm:block h-5 w-5 shrink-0 text-destructive/70" />'
);
content = content.replace(
  /<div className="flex items-center justify-center gap-3 p-5 bg-primary\/5">/g,
  '<div className="flex items-center justify-center gap-2 sm:gap-3 p-3 sm:p-5 bg-primary/5 text-center sm:text-left text-xs sm:text-base">'
);
content = content.replace(
  /<CheckCircle2 className="h-5 w-5 shrink-0 text-primary" \/>/g,
  '<CheckCircle2 className="hidden sm:block h-5 w-5 shrink-0 text-primary" />'
);

fs.writeFileSync(filePath, content);
console.log("Updated remaining rows!");
