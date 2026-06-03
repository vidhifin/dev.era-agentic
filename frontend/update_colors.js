const fs = require('fs');
const path = require('path');

const updateColors = (filePath) => {
  let content = fs.readFileSync(filePath, 'utf8');
  content = content.replace(/oklch\(0\.55 0\.22 250/g, 'oklch(0.72 0.19 160');
  content = content.replace(/oklch\(0\.65 0\.22 250/g, 'oklch(0.80 0.19 160');
  content = content.replace(/oklch\(0\.45 0\.22 250/g, 'oklch(0.65 0.19 160');
  // Enhance highlight box shadow
  content = content.replace(
    /boxShadow: focused === name \? "0 0 0 3px oklch\(([^)]+)\)" : "none"/g,
    'boxShadow: focused === name ? "0 0 0 3px oklch($1), 0 0 15px oklch($1)" : "none"'
  );
  fs.writeFileSync(filePath, content);
};

updateColors(path.join(__dirname, 'app', 'login', 'page.tsx'));
updateColors(path.join(__dirname, 'app', 'signup', 'page.tsx'));
