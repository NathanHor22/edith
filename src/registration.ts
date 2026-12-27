import { parse } from 'csv-parse/browser/esm/sync';

export class RequestError extends Error {
  constructor(message: string, readonly status = 400) { super(message); }
}

const header = (s: string) => s.toLowerCase().trim().replace(/[^a-z0-9]+/g, '_').replace(/_+$/, '');
const isYes = (s: string) => /^(yes|true|1)$/i.test(s);

function profile(value: string, row: number) {
  if (!value) return '';
  const m = /^(?:https?:\/\/)?(?:(?:www\.)?linkedin\.com)?\/in\/([a-z0-9_.%-]+)\/?(?:\?[^ ]*)?$/i.exec(value)
    ?? /^([a-z0-9_-]{2,100})$/i.exec(value);
  if (!m) throw new RequestError('Invalid LinkedIn profile on row ' + row);
  return 'https://www.linkedin.com/in/' + m[1] + '/';
}

// Ignore unrelated fields (including ticket payment and QR codes).
export function registrationRows(csv: string) {
  let table: string[][];
  try {
    table = parse(csv, { bom: true, trim: true, skip_empty_lines: true, max_record_size: 16384 });
  } catch { throw new RequestError('Invalid CSV'); }
  if (table.length < 2 || table.length > 2001) throw new RequestError('Import 1–2000 rows per file.');
  const keys = table.shift()!.map(header);
  if (new Set(keys).size !== keys.length) throw new RequestError('Duplicate column names');
  const seen = new Map<string, string>();
  const rows = [];
  for (const [i, cells] of table.entries()) {
    const row = i + 2;
    const field = (...names: string[]) => {
      const key = names.find(n => keys.includes(n));
      const s = key ? cells[keys.indexOf(key)].trim() : '';
      if (s.length > 256 || /\p{Cc}/u.test(s)) throw new RequestError('Invalid field on row ' + row);
      return s;
    };
    const external = field('guest_id', 'guest_api_id', 'attendee_id', 'api_id');
    const name = field('name', 'full_name') || [field('first_name'), field('last_name')].join(' ').trim();
    const email = field('email', 'email_address');
    const phone = field('phone_number', 'phone');
    const linkedin = profile(field('linkedin', 'linkedin_profile', 'linkedin_url'), row);
    if (!external || !name || (email && !/^[^@\s]+@[^@\s]+$/.test(email)) ||
        (phone && !/^\+?[\d ().-]{5,40}$/.test(phone))) {
      throw new RequestError('Check guest ID, name, email and phone on row ' + row);
    }
    // Approval is explicit, even for imports from another ticketing system.
    const active = Number(/^(approved|attending|confirmed)$/i.test(field('approval_status','status')));
    const share = (email && isYes(field('share_email')) ? 1 : 0) |
                  (phone && isYes(field('share_phone')) ? 2 : 0) |
                  (linkedin && isYes(field('share_linkedin')) ? 4 : 0);
    const accept = Number(isYes(field('accept_incoming')));
    const data = { external, name, email, phone, linkedin, active, share, accept };
    if (seen.has(external)) {
      if (seen.get(external) !== JSON.stringify(data)) throw new RequestError('Conflicting guest ID on row ' + row);
      continue;
    }
    seen.set(external, JSON.stringify(data));
    rows.push({ id: crypto.randomUUID(), ...data });
  }
  return rows;
}

export type Contact = { name: string; email: string | null; phone: string | null; linkedin: string | null };

function quote(s: string | null) {
  const value = (s ?? '').trim();
  // Escape spreadsheet formulas, including international phone prefixes.
  return '"' + (/^[=+@-]/.test(value) ? "'" : '') + value.replaceAll('"','""') + '"';
}

export function contactCSV(contacts: Contact[]) {
  return ['Name,Email,Phone,LinkedIn', ...contacts.map(c =>
    [c.name, c.email, c.phone, c.linkedin].map(quote).join(','))].join('\r\n') + '\r\n';
}
