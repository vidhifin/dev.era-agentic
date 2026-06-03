const fs = require('fs');
const path = require('path');

const replaceInFile = (filePath) => {
  if (fs.existsSync(filePath)) {
    let content = fs.readFileSync(filePath, 'utf8');
    // Replace "ERA Intelligence"
    content = content.replace(/ERA Intelligence/g, "ERA AI");
    // Replace "Era Agentic"
    content = content.replace(/Era Agentic/g, "ERA AI");
    
    fs.writeFileSync(filePath, content);
  }
};

const appDir = path.join(__dirname, 'app');

replaceInFile(path.join(appDir, 'login', 'page.tsx'));
replaceInFile(path.join(appDir, 'signup', 'page.tsx'));
replaceInFile(path.join(appDir, 'page.tsx'));

console.log("Updated brand names to ERA AI successfully.");
