// Explicit allowlist: Vercel publishes customer files and artwork only.
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const output = path.join(root, 'public-dist');
const stage = fs.mkdtempSync(path.join(root, '.public-build-'));
let previous;
const publicPath = /^(?:index\.html|(?:menu|events|happy-hour|groups|gallery)\/index\.html|events\/\d+\/(?:index\.html|calendar\.ics|poster\.jpg)|menu\/qr\.png|qr\.png|robots\.txt|sitemap\.xml|(?:style|photography)\.css|(?:app|neon|site|venue-clock|photography|public-menu)\.js)$/;
function validateTree(directory, customerPages, prefix = '') {
  for (const name of fs.readdirSync(directory)) {
    const file = path.join(directory, name);
    const relative = prefix + name;
    const info = fs.lstatSync(file);
    if (info.isSymbolicLink() || (!info.isDirectory() && !info.isFile())) {
      throw new Error('Unsupported public build entry: ' + relative);
    }
    if (info.isDirectory()) {
      validateTree(file, customerPages, relative + '/');
      continue;
    }
    if ((customerPages && !publicPath.test(relative)) ||
        /(?:^|\/)\.[^/]*|\.(?:py|sqlite(?:3)?(?:-wal|-shm)?|db|dump|sql|csv|pdf|env|pem|key|bak|backup|zip|gz|tar|7z|bz2|xz|log)$/i.test(relative)) {
      throw new Error('Private or unexpected file in public build: ' + relative);
    }
    if (/\.(?:html|js|json|map|txt|svg|css)$/i.test(relative)) {
      const content = fs.readFileSync(file, 'utf8');
      if (/\.html$/i.test(relative) && (/<form\b/i.test(content) ||
          /(?:href|src|action)\s*=\s*["']?\/(?:staff|owner|team-clock|api\/staff)(?=[\s/"'?#>])/i.test(content))) {
        throw new Error('Private form or staff link in public build: ' + relative);
      }
      if (/postgres(?:ql)?:\/\/|sb_secret_|-----BEGIN [^-]*PRIVATE KEY|SUPABASE_SERVICE_ROLE_KEY/.test(content)) {
        throw new Error('Sensitive configuration detected in public build: ' + relative);
      }
      for (const match of content.matchAll(/eyJ[A-Za-z0-9_-]+\.(eyJ[A-Za-z0-9_-]+)\.[A-Za-z0-9_-]+/g)) {
        let claims;
        try { claims = JSON.parse(Buffer.from(match[1], 'base64url').toString('utf8')); } catch { continue; }
        if (claims.role === 'service_role') throw new Error('Privileged token detected in public build: ' + relative);
      }
    }
  }
}
try {
  validateTree(path.join(root, 'public-site'), true);
  validateTree(path.join(root, 'assets'), false);
  const next = path.join(stage, 'next');
  fs.cpSync(path.join(root, 'public-site'), next, {recursive: true});
  fs.cpSync(path.join(root, 'assets'), path.join(next, 'assets'), {recursive: true});
  if (fs.existsSync(output)) {
    previous = path.join(stage, 'previous');
    fs.renameSync(output, previous);
  }
  try {
    fs.renameSync(next, output);
  } catch (error) {
    if (previous) fs.renameSync(previous, output);
    throw error;
  }
} finally {
  // Preserve the previous build for recovery if rollback failed.
  if (!previous || fs.existsSync(output)) fs.rmSync(stage, {recursive: true, force: true});
}
console.log('Built public customer website. No server, database, or employee files included.');
