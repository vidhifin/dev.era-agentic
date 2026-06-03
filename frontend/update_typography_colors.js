const fs = require('fs');
const path = require('path');

const updateTypographyColors = (filePath) => {
  let content = fs.readFileSync(filePath, 'utf8');
  
  const replacements = [
    { regex: /#(5a5850|4a4840|5a5040|4a4030|5a5848|8a8a8a)/gi, replacement: '#a1a1aa' },
    { regex: /#(3a3830|3a3828|3a3820)/gi, replacement: '#71717a' },
    { regex: /#(2e2c28|2e2e28)/gi, replacement: '#52525b' },
    { regex: /#(8a8060|7a7060|8a7850)/gi, replacement: '#d4d4d8' },
    { regex: /#(d8c888)/gi, replacement: '#e4e4e7' },
    { regex: /#(f0e8d0|e8e0cc)/gi, replacement: '#ffffff' },
  ];

  replacements.forEach(({ regex, replacement }) => {
    content = content.replace(regex, replacement);
  });

  fs.writeFileSync(filePath, content);
};

const signupPath = path.join(__dirname, 'app', 'signup', 'page.tsx');
let signupContent = fs.readFileSync(signupPath, 'utf8');
signupContent = signupContent.replace(
  'ERA combines institutional-grade research with the speed of AI — giving every investor an edge that was previously reserved for hedge funds.',
  'Institutional-grade analytics, AI-powered signals, and real-time intelligence — built for the serious investor.'
);
fs.writeFileSync(signupPath, signupContent);

updateTypographyColors(path.join(__dirname, 'app', 'login', 'page.tsx'));
updateTypographyColors(signupPath);

console.log("Colors and text updated successfully.");
