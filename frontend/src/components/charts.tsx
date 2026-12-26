import { type ReactNode, useId, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Panel } from "./ui";

export interface Series {
  key: string;
  label: string;
  color: string;
}

type Row = { label: string } & Record<string, string | number | null>;

interface Props {
  title: string;
  note?: string;
  rows: Row[];
  series: Series[];
  format: (value: number) => string;
  stacked?: boolean;
  domain?: [number, number];
  actions?: ReactNode;
}

const TICK = { fill: "var(--muted)", fontSize: 12 };

/** A bar chart that can also be read as a table. */
export function ChartPanel({ title, note, rows, series, format, stacked, domain, actions }: Props) {
  const [table, setTable] = useState(false);
  const id = useId();
  return (
    <Panel
      title={title}
      actions={
        <div className="flex items-center gap-3">
          {actions}
          <button
            type="button"
            aria-pressed={table}
            aria-controls={id}
            onClick={() => setTable(!table)}
            className="text-xs text-muted underline hover:text-ink"
          >
            {table ? "Show chart" : "Show table"}
          </button>
        </div>
      }
    >
      <div id={id}>
        {table ? (
          <div className="max-h-64 overflow-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-line text-left text-muted">
                  <th scope="col" className="py-1.5 pr-3 font-medium">
                    {title}
                  </th>
                  {series.map((item) => (
                    <th key={item.key} scope="col" className="px-2 text-right font-medium">
                      {item.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.label} className="border-b border-line last:border-0">
                    <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                      {row.label}
                    </th>
                    {series.map((item) => {
                      const value = row[item.key];
                      return (
                        <td key={item.key} className="px-2 text-right tabular-nums">
                          {typeof value === "number" ? format(value) : "–"}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="h-64" role="img" aria-label={`${title}. Use “Show table” for the values.`}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rows} margin={{ top: 8, right: 0, bottom: 0, left: 0 }} barGap={2}>
                <CartesianGrid vertical={false} stroke="var(--line)" />
                <XAxis
                  dataKey="label"
                  tick={TICK}
                  tickLine={false}
                  axisLine={{ stroke: "var(--line)" }}
                  minTickGap={12}
                />
                <YAxis
                  tick={TICK}
                  tickLine={false}
                  axisLine={false}
                  width={52}
                  domain={domain}
                  allowDecimals={domain !== undefined}
                  tickFormatter={format}
                />
                <Tooltip
                  cursor={{ fill: "var(--sunken)", opacity: 0.6 }}
                  formatter={(value) => format(Number(value))}
                  contentStyle={{
                    background: "var(--surface)",
                    border: "1px solid var(--line)",
                    borderRadius: 6,
                    fontSize: 13,
                  }}
                  itemStyle={{ color: "var(--ink)" }}
                  labelStyle={{ color: "var(--ink)", fontWeight: 600 }}
                />
                {series.length > 1 && (
                  <Legend
                    iconType="square"
                    iconSize={10}
                    itemSorter={null}
                    formatter={(label) => <span className="text-xs text-ink">{label}</span>}
                  />
                )}
                {series.map((item, index) => (
                  <Bar
                    key={item.key}
                    dataKey={item.key}
                    name={item.label}
                    fill={item.color}
                    stackId={stacked ? "all" : undefined}
                    stroke={stacked ? "var(--surface)" : undefined}
                    strokeWidth={stacked ? 1 : 0}
                    maxBarSize={24}
                    radius={!stacked || index === series.length - 1 ? [4, 4, 0, 0] : 0}
                    isAnimationActive={false}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
      {note && <p className="mt-3 text-xs text-muted">{note}</p>}
    </Panel>
  );
}
