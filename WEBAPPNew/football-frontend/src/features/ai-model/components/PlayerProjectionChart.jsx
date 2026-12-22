import { Bar, CartesianGrid, ComposedChart, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { PALETTE, STACK_MEASURE_SERIES, STACK_TOTAL_SERIES, getMeasureMeta } from "../utils/playerRankings";

export default function PlayerProjectionChart({
  activeChartView, activeChartData, activeChartMeasure, activePlayerSummary, comparisonSummary, activeStackedChartData,
}) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      {activeChartView === "line" ? (
        <LineChart data={activeChartData} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.24)" />
          <XAxis dataKey="label" tick={{ fill: "var(--color-muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fill: "var(--color-muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
          <Tooltip
            formatter={(value, name) => [
              getMeasureMeta(activeChartMeasure).format(Number(value) || 0),
              name,
            ]}
            labelFormatter={(label, payload) => {
              const point = payload?.[0]?.payload;
              if (!point) return label;
              if (!point.opponent && !point.venue) return label;
              const venueText = point.venue ? ` (${point.venue})` : "";
              return `${label} · vs ${point.opponent || ""}${venueText}`;
            }}
            contentStyle={{
              borderRadius: "16px",
              border: `1px solid ${PALETTE.border}`,
              boxShadow: "0 14px 30px rgba(15,23,42,0.12)",
            }}
          />
          <Line
            type="monotone"
            dataKey="value"
            name={activePlayerSummary.displayName}
            stroke={PALETTE.gold}
            strokeWidth={3}
            dot={{ r: 4, fill: PALETTE.gold }}
            activeDot={{ r: 6 }}
          />
          {comparisonSummary ? (
            <Line
              type="monotone"
              dataKey="compareValue"
              name={comparisonSummary.displayName}
              stroke="#94a3b8"
              strokeWidth={2.5}
              strokeDasharray="6 4"
              dot={{ r: 3, fill: "#94a3b8" }}
              activeDot={{ r: 5 }}
              connectNulls={false}
            />
          ) : null}
        </LineChart>
      ) : (
        <ComposedChart data={activeStackedChartData} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.24)" />
          <XAxis dataKey="label" tick={{ fill: "var(--color-muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fill: "var(--color-muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
          <Tooltip
            formatter={(value, name) => {
              const label =
                STACK_MEASURE_SERIES.find((series) => series.key === name)?.label ||
                (name === STACK_TOTAL_SERIES.key ? STACK_TOTAL_SERIES.label : name);
              return [`${(Number(value) || 0).toFixed(2)} pts`, label];
            }}
            labelFormatter={(label, payload) => {
              const point = payload?.[0]?.payload;
              if (!point) return label;
              const venueText = point.venue ? ` (${point.venue})` : "";
              return `${label} · vs ${point.opponent || ""}${venueText}`;
            }}
            contentStyle={{
              borderRadius: "16px",
              border: `1px solid ${PALETTE.border}`,
              boxShadow: "0 14px 30px rgba(15,23,42,0.12)",
            }}
          />
          <Legend
            verticalAlign="bottom"
            formatter={(value) =>
              STACK_MEASURE_SERIES.find((series) => series.key === value)?.label ||
              (value === STACK_TOTAL_SERIES.key ? STACK_TOTAL_SERIES.label : value)
            }
          />
          <ReferenceLine y={0} stroke="rgba(15,23,42,0.35)" />
          {STACK_MEASURE_SERIES.map((series) => (
            <Bar
              key={series.key}
              dataKey={series.key}
              name={series.key}
              stackId="points"
              fill={series.color}
              stroke="rgba(15,23,42,0.18)"
              strokeWidth={1}
            />
          ))}
          <Line
            type="monotone"
            dataKey={STACK_TOTAL_SERIES.key}
            name={STACK_TOTAL_SERIES.key}
            stroke={STACK_TOTAL_SERIES.color}
            strokeWidth={3}
            dot={{ r: 4, fill: STACK_TOTAL_SERIES.color, stroke: "var(--color-surface)", strokeWidth: 1.5 }}
            activeDot={{ r: 6, fill: STACK_TOTAL_SERIES.color, stroke: "var(--color-surface)", strokeWidth: 1.5 }}
          />
        </ComposedChart>
      )}
    </ResponsiveContainer>
  );
}
