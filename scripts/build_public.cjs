// Explicit allowlist: Vercel publishes customer files and artwork only.
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const output = path.join(root, 'public-dist');
fs.mkdirSync(output, {recursive: true});
fs.cpSync(path.join(root, 'public-site'), output, {recursive: true});
fs.cpSync(path.join(root, 'assets'), path.join(output, 'assets'), {recursive: true});
console.log('Built public customer website. No server, database, or employee files included.');
