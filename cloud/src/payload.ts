import { z } from "zod";

export const identifier = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/);

const optionalField = z.string().max(512).nullish().transform((value) => value ?? undefined);
const contact = z.object({
  name: z.string().trim().min(1).max(200),
  company: optionalField,
  email: optionalField,
  phone: optionalField,
  linkedin: optionalField,
}).strict();

const recipient = z.object({
  assignment_id: identifier,
  delivery_email: z.email().max(254),
  contacts: z.array(contact).max(499),
}).strict();

export const finalisation = z.object({
  event_id: identifier,
  version: z.number().int().positive(),
  recipients: z.array(recipient).max(500),
}).strict().superRefine(({ recipients }, context) => {
  const assignments = new Set<string>();
  const emails = new Set<string>();
  for (const { assignment_id, delivery_email } of recipients) {
    const email = delivery_email.toLowerCase();
    if (assignments.has(assignment_id) || emails.has(email)) {
      context.addIssue({ code: "custom", message: "Duplicate recipient" });
      return;
    }
    assignments.add(assignment_id);
    emails.add(email);
  }
});

export type Recipient = z.output<typeof recipient>;

const fields = ["name", "company", "email", "phone", "linkedin"] as const;
const labels = ["Name", "Company", "Email", "Phone", "LinkedIn"];

function csvCell(value: string): string {
  // Spreadsheet programs may ignore whitespace/control characters before a formula.
  const safe = /^[\s\p{Cf}]*[=+\-@＝＋－＠]|^[\t\r\n]/u.test(value) ? "'" + value : value;
  return '"' + safe.replaceAll('"', '""') + '"';
}

function htmlCell(value: string): string {
  return value.replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
}

export function render(contacts: Recipient["contacts"]): { csv: string; html: string } {
  const rows = contacts.map((entry) => fields.map((field) => entry[field] ?? ""));
  const csv = [labels, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
  const headers = labels.map((label) => "<th scope=\"col\">" + label + "</th>").join("");
  const cells = rows.map((row) => "<tr>" +
    row.map((value) => "<td>" + htmlCell(value) + "</td>").join("") + "</tr>").join("");
  const html = rows.length
    ? "<h1>Your Edith contacts</h1><table><thead><tr>" + headers +
      "</tr></thead><tbody>" + cells + "</tbody></table>"
    : "<h1>Your Edith contacts</h1><p>There were no contacts shared with you.</p>";
  return { csv, html };
}
