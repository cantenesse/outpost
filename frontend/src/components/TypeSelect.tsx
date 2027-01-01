import type { TypeBrief } from "../api";

type Props = {
  types: TypeBrief[];
  /** Blank is Other. */
  value: string;
  onChange: (typeId: string) => void;
  id?: string;
  label?: string;
};

/** Picks a device type; Other is having none (PRD-0004). */
export function TypeSelect({ types, value, onChange, id, label }: Props) {
  return (
    <select id={id} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {types.map((type) => (
        <option key={type.id} value={type.id}>
          {type.name}
        </option>
      ))}
      <option value="">Other</option>
    </select>
  );
}
