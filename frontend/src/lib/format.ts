const INR_FMT = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatInr(paise: number): string {
  const rupees = paise / 100;
  return INR_FMT.format(rupees);
}

export function formatDateDisplay(isoOrDate: string | null | undefined): string {
  if (!isoOrDate) return "—";
  const d = new Date(isoOrDate.length === 10 ? `${isoOrDate}T00:00:00+05:30` : isoOrDate);
  if (Number.isNaN(d.getTime())) return isoOrDate;
  return d.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "Asia/Kolkata",
  });
}

export function formatDateTimeIst(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
    timeZone: "Asia/Kolkata",
  });
}

const CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";
const GSTIN_REGEX = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

export function isValidGstin(raw: string): boolean {
  const g = raw.replace(/\s+/g, "").toUpperCase();
  if (!GSTIN_REGEX.test(g)) return false;
  let total = 0;
  for (let i = 0; i < 14; i += 1) {
    const ch = g[i];
    if (!ch) return false;
    const idx = CHARSET.indexOf(ch);
    if (idx < 0) return false;
    const prod = idx * (i % 2 === 0 ? 1 : 2);
    total += Math.floor(prod / 36) + (prod % 36);
  }
  const check = CHARSET[(36 - (total % 36)) % 36];
  return check === g[14];
}
