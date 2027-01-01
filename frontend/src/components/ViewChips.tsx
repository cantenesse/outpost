type Props<K extends string> = {
  /** What the choice is about, for a screen reader. */
  label: string;
  views: [K, string][];
  shown: K;
  onPick: (view: K) => void;
};

/** Picks which of a card's graphs is shown. */
export function ViewChips<K extends string>({ label, views, shown, onPick }: Props<K>) {
  return (
    <div className="chips" role="group" aria-label={label}>
      {views.map(([key, name]) => (
        <button type="button" className="chip" key={key} aria-pressed={shown === key} onClick={() => onPick(key)}>
          {name}
        </button>
      ))}
    </div>
  );
}
