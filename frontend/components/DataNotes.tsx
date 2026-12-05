/**
 * components/DataNotes.tsx
 *
 * Caveats the backend found in the data (a truncated revenue history, a
 * missing tag, a likely stock split, a clipped beta, a generic default),
 * shown next to the numbers they affect rather than only in server logs.
 */

"use client";

interface DataNotesProps {
  warnings: string[];
}

export default function DataNotes({ warnings }: DataNotesProps) {
  if (!warnings.length) return null;
  return (
    <div className="card rounded-2xl px-5 py-4">
      <h2 className="text-[11px] font-medium uppercase tracking-[0.1em] text-muted">Data notes</h2>
      <ul className="mt-2 flex flex-col gap-1.5 text-xs leading-snug text-ink">
        {warnings.map((warning) => (
          <li key={warning} className="flex gap-2">
            <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-[var(--color-accent-c)]" />
            <span>{warning}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
