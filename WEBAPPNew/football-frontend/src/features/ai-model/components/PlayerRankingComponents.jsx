import React from "react";
import teamColors from "../../../utils/team_colors.js";
import { PALETTE, formatPrice, getBarIntensity } from '../utils/playerRankings.js';

export function TeamColorDot({ teamName }) {
  const color = teamColors?.[teamName] || "#6b7280";

  return (
    <span
      className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
      style={{
        backgroundColor: color,
        boxShadow: `0 0 0 1px rgba(255,255,255,0.18), 0 0 10px ${color}33`,
      }}
    />
  );
}

function measureColor(value, range) {
  const intensity = getBarIntensity(value, range);
  const boostedIntensity = Math.min(1, Math.pow(intensity, 2.2) * 1.5);
  const alpha = 0.015 + boostedIntensity * 0.52;

  return `rgba(22, 163, 74, ${alpha})`;
}

export const PlayerRow = React.memo(function PlayerRow({
  row,
  idx,
  displayedGWs,
  selectedMeasure,
  formatter,
  onOpen,
  pointBarRanges,
  compact,
}) {
  const priceColor = row.priceChangePercent > 0 ? "var(--positive-text, #15803d)" : row.priceChangePercent < 0 ? "var(--danger-text, #b91c1c)" : "var(--color-muted)";
  const change = Number.isFinite(row.priceChangePercent) ? `${row.priceChangePercent.toFixed(1)}%` : "-";
  const ownership = Number.isFinite(row.selected) ? `${row.selected.toFixed(1)}%` : "-";

  return (
    <tr
      onClick={() => onOpen(row.nameKey)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen(row.nameKey);
        }
      }}
      tabIndex={0}
      role="button"
      aria-label={`Open player details for ${row.displayName}`}
      className="cursor-pointer"
      style={{
        background: idx % 2 === 0 ? "var(--color-surface)" : "var(--surface-subtle)",
      }}
    >
      {compact ? (
        <td className="projection-player">
          <div className="flex items-baseline gap-1">
            <strong className="truncate" title={row.displayName}>{row.displayName}</strong>
            <span className="ml-auto text-xs font-medium">{Number.isFinite(row.value) ? formatPrice(row.value) : "-"}</span>
          </div>
          <div className="flex items-center gap-1 truncate text-xs text-slate-600">
            <TeamColorDot teamName={row.teamName} />
            <span className="truncate">{row.teamName || row.teamCode || "-"}</span>
            <span>· {row.position}</span>
          </div>
          <div className="flex gap-2 text-[11px] leading-4 text-slate-600">
            <span title="Selected">Sel {ownership}</span>
            <span title="Price change" style={{ color: priceColor }}>Δ {change}</span>
          </div>
        </td>
      ) : (
        <>
          <td
            className="sticky left-0 z-[1] w-[140px] max-w-[140px] px-3 py-3 font-semibold sm:w-[220px] sm:max-w-[220px] sm:px-4"
            style={{
              background: idx % 2 === 0 ? "var(--color-surface)" : "var(--surface-subtle)",
              borderBottom: "1px solid var(--line)",
            }}
          >
            <div className="truncate text-[13px] sm:text-sm" title={row.displayName}>
              {row.displayName}
            </div>
          </td>

          <td className="px-4 py-3" style={{ borderBottom: "1px solid var(--line)" }}>
            {row.position || "-"}
          </td>

          <td className="px-4 py-3" style={{ borderBottom: "1px solid var(--line)" }}>
            <div className="inline-flex items-center gap-2">
              <TeamColorDot teamName={row.teamName} />
              <span>{row.teamName || row.teamCode || "-"}</span>
            </div>
          </td>

          <td className="px-4 py-3 text-right" style={{ borderBottom: "1px solid var(--line)" }}>
            {Number.isFinite(row.value) ? formatPrice(row.value) : "-"}
          </td>

          <td className="px-4 py-3 text-right" style={{ borderBottom: "1px solid var(--line)" }}>
            {ownership}
          </td>

          <td
            className="px-4 py-3 text-right font-semibold"
            style={{
              borderBottom: "1px solid var(--line)",
              color: priceColor,
            }}
          >
            {change}
          </td>
        </>
      )}

      {displayedGWs.map((gw) => {
        const cell = row.gwMeasures[gw]?.[selectedMeasure] ?? 0;
        return (
          <td
            key={gw}
            className="px-4 py-3 text-right"
            style={{ backgroundColor: measureColor(cell, pointBarRanges.gw), borderBottom: "1px solid var(--line)", borderLeft: "1px solid var(--line)" }}
          >
            {formatter(cell)}
          </td>
        );
      })}

      <td
        className="px-4 py-3 text-right font-semibold"
        style={{ borderBottom: "1px solid var(--line)", color: compact ? "var(--positive-text, #21624f)" : PALETTE.gold }}
      >
        {formatter(row.totalMeasure)}
      </td>
    </tr>
  );
});
