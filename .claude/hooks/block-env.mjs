// PreToolUse hook: blocks reads/edits of .env and secret files. Exit 2 = block (fail closed).
import { readFileSync } from 'node:fs';
// .env or .env.* / .env* / .env? not preceded by a word char (keeps process.env); only exactly .env.example passes
const ENV = /(?<!\w)\.env(?!\w)(?!\.example(?![\w.*?-]))/i;
const KEY = /\.(pem|key)(?=$|[\s"'`;|&()*?}\]>,])/i; // *.pem, *.key
const FILE_END_ENV = /\.env$/i; // prod.env (file tools only)
const FILE_TOOLS = ['Read', 'Edit', 'Write', 'NotebookEdit', 'Grep', 'Glob'];
const SHELLS = ['Bash', 'PowerShell'];
const bad = (s, file) => typeof s === 'string' && (ENV.test(s) || KEY.test(s) || (file && FILE_END_ENV.test(s.trim().replace(/["']+$/, ''))));
try {
  const { tool_name: tool, tool_input: i = {} } = JSON.parse(readFileSync(0, 'utf8'));
  if (typeof tool !== 'string') throw new Error('no tool_name');
  let hit = false;
  if (FILE_TOOLS.includes(tool)) {
    const keys = ['file_path', 'notebook_path', 'path', 'glob', ...(tool === 'Glob' ? ['pattern'] : [])];
    hit = keys.some((k) => bad(i[k], true));
  } else if (SHELLS.includes(tool)) hit = bad(i.command, false);
  if (hit) { console.error('Blocked: access to .env / secret files is not allowed in this project.'); process.exit(2); }
} catch {
  console.error('Blocked: could not validate tool input.');
  process.exit(2);
}
