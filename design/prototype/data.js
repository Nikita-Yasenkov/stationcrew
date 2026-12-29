// Sample content for the prototype. Nothing here is real.
const CODE_BASE = `import { ordersQuery } from './orders';

const BATCH = 500;

export async function* exportCsv(filters) {
  let cursor = null;
  do {
    const page = await ordersQuery(filters, { cursor });
    yield page.rows.map(toCsvRow).join('\\n');
    cursor = page.next;
  } while (cursor);
}

function toCsvRow(o) {
  return [o.id, o.date, o.customer, o.total, o.status]
    .join(',');
}
`;
const CODE_NEW = `import { ordersQuery } from './orders';

const BATCH = 500;

export async function* exportCsv(filters) {
  yield 'id,date,customer,total,status\\n';
  let cursor = null;
  do {
    const page = await ordersQuery(filters, { cursor, take: BATCH });
    yield page.rows.map(toCsvRow).join('\\n') + '\\n';
    cursor = page.next;
  } while (cursor);
}

function toCsvRow(o) {
  return [o.id, o.date, o.customer, o.total, o.status]
    .map(quote)
    .join(',');
}
`;
const PAGE_SAVED = `import { Download } from './icons';

export function OrdersPage({ filters }) {
  return (
    <section>
      <h1>Orders</h1>
      <Filters value={filters} />
      <OrdersTable filters={filters} />
    </section>
  );
}
`;
const PAGE_MINE = PAGE_SAVED.replace('<h1>Orders</h1>', '<h1>All orders</h1>');
const PAGE_THEIRS = PAGE_SAVED.replace('      <OrdersTable', '      <Download href={exportUrl(filters)} />\n      <OrdersTable');

const makeFiles = () => ({
  'src/export.ts': { text: CODE_NEW, saved: CODE_NEW, base: CODE_BASE, by: 'Implementer' },
  'src/orders.tsx': { text: PAGE_MINE, saved: PAGE_SAVED },
  'src/orders.ts': { text: "export async function ordersQuery(filters, { cursor, take = 100 }) {\n  return db.orders.page({ where: toWhere(filters), cursor, take });\n}\n" },
  'src/refunds.ts': { text: "// A partial refund keeps the order status 'Paid'.\nexport const isRefunded = (o) => o.refunded >= o.total;\n" },
  'tests/export.test.ts': { text: "test('keeps the current filters', async () => {\n  const csv = await collect(exportCsv({ status: 'Paid' }));\n  expect(csv).not.toContain('Refunded');\n});\n" },
  'docs/orders.md': { text: "# Orders\n\nFilter orders by status, date or customer.\n" },
  'package.json': { text: '{\n  "name": "orderdesk",\n  "scripts": { "dev": "vite", "test": "vitest" }\n}\n' },
});

const LOG = {
  Implementer: ['Read src/orders.ts', 'Edited src/export.ts', 'Edited src/orders.tsx', 'Read src/refunds.ts'],
  Researcher: ['Read schema.sql', 'Read src/refunds.ts', 'Searching “partial refund”'],
  Tester: ['Read tests/orders.test.tsx', 'Created tests/export.test.ts', '$ npm test -- export'],
  'Docs writer': ['Read docs/orders.md', 'Writing docs/export.md'],
  Planner: ['Read package.json', 'Wrote a plan with 3 steps'],
};

const PROVIDERS = () => [
  { id: 'cc', n: 'Claude Code', st: 'ok', models: ['Opus', 'Sonnet', 'Haiku'], sub: 'Signed in' },
  { id: 'cx', n: 'Codex', st: 'sign', models: ['Default'], sub: 'Signed out' },
  { id: 'cu', n: 'Cursor', st: 'none', models: ['Auto'], cmd: 'curl https://cursor.com/install -fsS | bash' },
  { id: 'ol', n: 'Ollama', st: 'off', local: 1, models: ['Local model'], sub: 'Installed, not running', cmd: 'ollama serve' },
  { id: 'lm', n: 'LM Studio', st: 'none', local: 1, models: ['Local model'] },
  { id: 'ge', n: 'Gemini CLI', st: 'none', models: ['Default'], cmd: 'npm install -g @google/gemini-cli' },
  { id: 'co', n: 'Copilot CLI', st: 'none', models: ['Default'], cmd: 'npm install -g @github/copilot' },
  { id: 'oc', n: 'OpenCode', st: 'none', models: ['Default'] },
  { id: 'ai', n: 'Aider', st: 'none', models: ['Default'] },
  { id: 'go', n: 'Goose', st: 'none', models: ['Default'] },
  { id: 'qw', n: 'Qwen Code', st: 'none', models: ['Default'] },
  { id: 'll', n: 'llama.cpp', st: 'none', local: 1, models: ['Local model'] },
];

const agent = (id, n, role, prov, model, effort, par, text) => ({ id, n, role, prov, model, effort, par, text });
const AGENTS = () => [
  agent('ma', 'Master', 'Talks to you and hands out work', 'cc', 'Opus', 'High', false, 'Answer directly when you can. Hand over work that can be checked on its own. Ask before changing a public API.'),
  agent('re', 'Researcher', 'Reads code and docs, changes nothing', 'cc', 'Haiku', 'Low', true, 'Report what you found and where. Do not edit files.'),
  agent('pl', 'Planner', 'Breaks a goal into steps', 'cc', 'Opus', 'High', false, 'Write the shortest plan that can be tested step by step.'),
  agent('im', 'Implementer', 'Writes code', 'cc', 'Sonnet', 'Medium', true, 'Follow the existing style. Ask when a requirement is unclear.'),
  agent('te', 'Tester', 'Writes and runs tests', 'cx', 'Default', 'Medium', true, 'Test behavior, not implementation. Report the command you ran.'),
  agent('do', 'Docs writer', 'Created by Master', 'cc', 'Haiku', 'Low', true, 'Write for someone new to the project.'),
];
const EXTRA_AGENTS = ['Reviewer', 'Security checker', 'Database expert', 'Release helper', 'Accessibility checker', 'Performance checker', 'Translator', 'Bug triager', 'Refactorer'];

const VARS = () => [
  { n: 'DATABASE_URL', scope: 'project', used: ['Terminals', 'Postgres MCP server'] },
  { n: 'GITHUB_TOKEN', scope: 'app', used: ['GitHub integration', 'Release helper'] },
  { n: 'STRIPE_TEST_KEY', scope: 'project', used: ['Terminals'] },
  { n: 'SENTRY_DSN', scope: 'project', used: [] },
];

const LISTS = () => ({
  skills: [
    { n: 'Write a migration', s: 'Used by Implementer', scope: 'app', on: true },
    { n: 'Browser testing', s: 'Used by Tester', scope: 'app', on: true },
    { n: 'Release notes', s: 'Used by Docs writer', scope: 'project', on: true },
    { n: 'Accessibility check', s: 'No agent uses it', scope: 'app', on: false },
  ],
  commands: [
    { n: '/plan', s: 'Plan the change, then wait for me', scope: 'app' },
    { n: '/test', s: 'Run the tests for what changed', scope: 'project' },
    { n: '/review', s: 'Review the open changes', scope: 'app' },
  ],
  memory: [
    { n: 'Use npm, not yarn', s: 'Added by you', scope: 'project' },
    { n: 'Partial refunds keep the status “Paid”', s: 'Added by Researcher, today', scope: 'project' },
    { n: 'The staging database resets every night', s: 'Added by you', scope: 'project' },
  ],
  integrations: [
    { n: 'GitHub', s: 'Signed in as demo-user', scope: 'app', st: 'ok' },
    { n: 'Linear', s: 'Signed in as demo-user', scope: 'app', st: 'ok' },
    { n: 'Slack', s: 'Signed out', scope: 'app', st: 'sign' },
  ],
  mcp: [
    { n: 'Postgres', s: '6 tools, all agents', scope: 'project', st: 'ok', on: true },
    { n: 'Playwright', s: '21 tools, Tester only', scope: 'app', st: 'ok', on: true },
    { n: 'Figma', s: 'Did not answer on port 3845', scope: 'app', st: 'fail', on: true },
  ],
});

const ORDERS = [
  ['1048', 'Dec 28', 'Mira Holt', '$84.00', 'Paid'],
  ['1047', 'Dec 28', 'Jonas Pike', '$19.50', 'Refunded'],
  ['1046', 'Dec 27', 'Ada Okoro', '$240.00', 'Paid'],
  ['1045', 'Dec 27', 'Leo Brandt', '$63.20', 'Pending'],
  ['1044', 'Dec 26', 'Priya Nair', '$112.75', 'Paid'],
];

const SITS = [
  ['one', 'One chat'], ['work', 'Editor and terminal'], ['four', 'Four agents, one question'], ['fifteen', '15 agents, long lists'],
  ['conflict', 'File changed while open'], ['failed', 'Agent failed'], ['signin', 'Sign-in needed'],
  ['first', 'First run'], ['noprov', 'No provider found'], ['empty', 'Empty project'], ['down', 'Server not running'],
];
