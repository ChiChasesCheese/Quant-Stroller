import { cn } from "@/lib/utils";

export function MultiSelect({
  label,
  options,
  selected,
  onChange,
}: {
  label: string;
  options: string[];
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  function toggle(option: string) {
    const next = selected.includes(option)
      ? selected.filter((o) => o !== option)
      : [...selected, option];
    onChange(next);
  }

  return (
    <div>
      <div className="mb-1 text-xs text-stripe-gray">{label}</div>
      <div className="flex flex-col overflow-hidden rounded-card border border-stripe-border bg-white">
        {options.map((o, i) => (
          <label
            key={o}
            className={cn(
              "flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm text-stripe-slate transition-all duration-200 ease-in-out hover:bg-stripe-bg",
              i !== options.length - 1 && "border-b border-stripe-border",
            )}
          >
            <input
              type="checkbox"
              checked={selected.includes(o)}
              onChange={() => toggle(o)}
              className="size-3.5 accent-stripe-blurple"
            />
            {o}
          </label>
        ))}
      </div>
    </div>
  );
}
