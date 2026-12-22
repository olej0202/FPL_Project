import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";
import { PlayerRow } from "./PlayerRankingComponents";
import "./projectionTable.css";

const GROUP_SIZE = 20;
const ROW_HEIGHT = 70;

// Keep native document scrolling, including inside the optimizer's scroll pane.
// Reserve the same space when a group moves out of view so the scroll position stays put.
function RowGroup({ rows, start, rowProps }) {
  const ref = useRef(null);
  const [visible, setVisible] = useState(start === 0);
  useEffect(() => {
    if (!start || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting && ref.current?.contains(document.activeElement)) return;
      setVisible(entry.isIntersecting);
    }, { rootMargin: "900px 0px" });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [start]);

  const end = Math.min(start + GROUP_SIZE, rows.length);
  return (
    <tbody ref={ref}>
      {visible || typeof IntersectionObserver === "undefined" ? (
        rows.slice(start, end).map((row, i) => (
          <PlayerRow key={row.nameKey} row={row} idx={start + i} {...rowProps} />
        ))
      ) : (
        <tr aria-hidden="true">
          <td colSpan={rowProps.displayedGWs.length + 2} style={{ height: (end - start) * ROW_HEIGHT }} />
        </tr>
      )}
    </tbody>
  );
}

function SortHeading({ active, direction, label, onClick }) {
  return (
    <th scope="col" aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : undefined}>
      <button type="button" onClick={onClick}>
        {label}
        {active ? <span aria-hidden="true">{direction === "asc" ? "▲" : "▼"}</span> : <ArrowUpDown size={12} />}
      </button>
    </th>
  );
}

export default memo(function ProjectionTable({
  rows, weeks, offset, onOffsetChange, sort, onSortWeek, onSortTotal,
  selectedMeasure, formatter, onOpen, pointBarRanges,
}) {
  const container = useRef(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const node = container.current;
    // Hidden optimizer tabs report zero. Keep the previous layout until shown again.
    const measure = () => {
      if (node.clientWidth) setWidth(node.clientWidth);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const compact = width < 960;
  // Reserve room for player info, the full-range total and readable sortable columns.
  const capacity = Math.max(1, Math.floor((width - 212) / 58));
  const page = offset < weeks.length ? Math.floor(offset / capacity) : 0;
  const start = compact ? page * capacity : 0;
  const visibleWeeks = useMemo(() => compact ? weeks.slice(start, start + capacity) : weeks,
    [weeks, start, capacity, compact]);
  const rowProps = { compact, displayedGWs: visibleWeeks, selectedMeasure, formatter, onOpen, pointBarRanges };
  const showPager = compact && weeks.length > capacity;

  return (
    <div ref={container} className={compact ? "projection-table is-compact" : "projection-table"}
      style={{ "--projection-row-height": ROW_HEIGHT + "px" }}>
      {showPager && (
        <div className="projection-weeks">
          <button type="button" aria-label="Previous gameweeks" disabled={!start}
            onClick={() => onOffsetChange(start - capacity)}><ChevronLeft size={18} /></button>
          <span aria-live="polite">
            GW {visibleWeeks[0]}{visibleWeeks.length > 1 && "–" + visibleWeeks.at(-1)}
            <span className="ml-2 font-normal text-slate-500">of {weeks[0]}–{weeks.at(-1)}</span>
          </span>
          <button type="button" aria-label="Next gameweeks" disabled={start + capacity >= weeks.length}
            onClick={() => onOffsetChange(start + capacity)}><ChevronRight size={18} /></button>
        </div>
      )}
      {rows.length === 0 ? (
        <p className="p-6 text-center text-sm text-slate-500">No players match the current filters.</p>
      ) : (
        <table className="w-full text-sm" aria-label="Player projections" aria-rowcount={rows.length + 1}>
          {compact && (
            <colgroup>
              <col style={{ width: Math.min(220, Math.max(140, width - 68 - 64 * visibleWeeks.length)) }} />
              {visibleWeeks.map(gw => <col key={gw} />)}
              <col style={{ width: 62 }} />
            </colgroup>
          )}
          <thead>
            <tr>
              <th scope="col" className="text-left">{compact ? "Player" : "Name"}</th>
              {!compact && <>
                <th scope="col" className="text-left">Position</th>
                <th scope="col" className="text-left">Team</th>
                <th scope="col">£</th>
                <th scope="col">Selected %</th>
                <th scope="col">Price Change %</th>
              </>}
              {visibleWeeks.map(gw => (
                <SortHeading key={gw} label={`GW ${gw}`} active={sort.type === "gw" && sort.gw === gw}
                  direction={sort.direction} onClick={() => onSortWeek(gw)} />
              ))}
              <SortHeading label="Total" active={sort.type === "total"} direction={sort.direction} onClick={onSortTotal} />
            </tr>
          </thead>
          {compact ? Array.from({ length: Math.ceil(rows.length / GROUP_SIZE) }, (_, i) => (
            <RowGroup key={i} rows={rows} start={i * GROUP_SIZE} rowProps={rowProps} />
          )) : (
            <tbody>
              {rows.map((row, idx) => <PlayerRow key={row.nameKey} row={row} idx={idx} {...rowProps} />)}
            </tbody>
          )}
        </table>
      )}
    </div>
  );
});
