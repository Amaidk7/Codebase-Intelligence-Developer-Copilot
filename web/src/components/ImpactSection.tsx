import type { ImpactItem } from "../types";

export function Section({ title, items }: { title: string; items?: ImpactItem[] }) {
  if (!items || items.length === 0) return <p className="muted">{title}: none found</p>;
  return (
    <div>
      <h4>{title} ({items.length})</h4>
      <ul>
        {items.map((item, index) => (
          <li key={index}>
            <code>{item.symbol}</code>{" "}
            <span className="badge">{item.relation} {item.confidence}</span>{" "}
            <span className="muted">{item.location}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Limitations({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="note">
      <strong>Limitations</strong>
      <ul>
        {items.map((text, index) => <li key={index}>{text}</li>)}
      </ul>
    </div>
  );
}