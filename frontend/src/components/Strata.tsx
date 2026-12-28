import type { Layer } from "../lib/types";
import { cx } from "./ui";

const ORDER: Exclude<Layer, null>[] = ["gold", "silver", "bronze"];
const COLOR = { gold: "bg-gold", silver: "bg-silver", bronze: "bg-bronze" };
export const LAYER_LABEL = { bronze: "Bronze", silver: "Prata", gold: "Ouro" } as const;

/** Assinatura visual: a camada medallion como estrato de sedimento. A faixa preenchida é a camada do objeto. */
export function Strata({ layer, className }: { layer: Layer; className?: string }) {
  return (
    <span className={cx("inline-flex flex-col gap-[2px] w-3 shrink-0", className)} aria-label={layer ? `Camada ${LAYER_LABEL[layer]}` : "Sem camada"} title={layer ? `Camada ${LAYER_LABEL[layer]}` : "Sem camada"}>
      {ORDER.map((l) => (
        <span key={l} className={cx("h-[3px] rounded-full", layer === l ? COLOR[l] : "bg-line")} />
      ))}
    </span>
  );
}

export function LayerTag({ layer }: { layer: Layer }) {
  if (!layer) return <span className="text-ink-3 text-xs">sem camada</span>;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-2">
      <Strata layer={layer} />
      {LAYER_LABEL[layer]}
    </span>
  );
}
