const fs = require('fs');
const path = require('path');
const util = require('util');

// Ensure logs directory exists
const logDir = path.join(__dirname, 'logs');
if (!fs.existsSync(logDir)) {
  fs.mkdirSync(logDir, { recursive: true });
}

const logFile = fs.createWriteStream(path.join(logDir, 'dev.log'), { flags: 'a' });

// Helper to format and write to both console and file
function logToFileAndConsole(originalMethod, ...args) {
  const message = util.format(...args);
  logFile.write(new Date().toISOString() + ' ' + message + '\n');
  originalMethod.apply(console, args);
}

const originalLog = console.log;
const originalError = console.error;
const originalWarn = console.warn;
const originalInfo = console.info;

console.log = (...args) => logToFileAndConsole(originalLog, ...args);
console.error = (...args) => logToFileAndConsole(originalError, ...args);
console.warn = (...args) => logToFileAndConsole(originalWarn, ...args);
console.info = (...args) => logToFileAndConsole(originalInfo, ...args);

// Catch unhandled exceptions and log them
process.on('uncaughtException', (err) => {
  logFile.write(new Date().toISOString() + ' UNCAUGHT EXCEPTION: ' + (err.stack || err) + '\n');
  originalError('UNCAUGHT EXCEPTION:', err);
  process.exit(1);
});

if (!Array.prototype.toSorted) {
  Object.defineProperty(Array.prototype, 'toSorted', {
    value: function(compareFn) { return this.slice().sort(compareFn); },
    enumerable: false,
    configurable: true,
    writable: true
  });
}
if (!Array.prototype.toReversed) {
  Object.defineProperty(Array.prototype, 'toReversed', {
    value: function() { return this.slice().reverse(); },
    enumerable: false,
    configurable: true,
    writable: true
  });
}
if (!Array.prototype.toSpliced) {
  Object.defineProperty(Array.prototype, 'toSpliced', {
    value: function(...args) { const copy = this.slice(); copy.splice(...args); return copy; },
    enumerable: false,
    configurable: true,
    writable: true
  });
}
if (!Array.prototype.with) {
  Object.defineProperty(Array.prototype, 'with', {
    value: function(index, value) { const copy = this.slice(); copy[index] = value; return copy; },
    enumerable: false,
    configurable: true,
    writable: true
  });
}
