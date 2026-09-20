import type { ReactNode } from "react";

function renderBlock(block: string, index: number): ReactNode {
  const lines = block.split(/\r?\n/).map((line) => line.trimEnd());
  const first = lines[0]?.trim() ?? "";

  if (first.startsWith("# ")) {
    return <h1 key={index} className="font-heading text-2xl font-semibold">{first.slice(2)}</h1>;
  }
  if (first.startsWith("## ")) {
    return <h2 key={index} className="mt-8 font-heading text-lg font-semibold">{first.slice(3)}</h2>;
  }
  if (lines.length > 0 && lines.every((line) => line.trimStart().startsWith("- "))) {
    return (
      <ul key={index} className="list-disc space-y-2 pl-5">
        {lines.map((line, itemIndex) => <li key={itemIndex}>{line.trim().slice(2)}</li>)}
      </ul>
    );
  }

  return <p key={index} className="leading-7">{lines.map((line) => line.trim()).join(" ")}</p>;
}

/** A deliberately small renderer for the controlled legal Markdown we ship.
 * It supports headings, paragraphs, and lists without putting a Markdown
 * parser in the browser or allowing document HTML to execute. */
export function LegalDocument({ markdown }: { markdown: string }) {
  return (
    <article className="flex flex-col gap-4 text-sm text-foreground">
      {markdown.trim().split(/\n\s*\n/).map(renderBlock)}
    </article>
  );
}
