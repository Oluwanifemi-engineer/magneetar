'use client';

import { useState, useEffect, useCallback } from 'react';
import { useStore } from '@/store/useStore';
import { getAPI } from '@/lib/api';
import { useToast } from '@/components/ui/Toast';
import { cn, relativeTime } from '@/lib/utils';
import type { WaariAsk, WaariBaseline } from '@/types';
import {
  Shield,
  AlertTriangle,
  Battery,
  Wifi,
  MapPin,
  Clock,
  Smartphone,
  ShieldCheck,
  MessageCircleQuestion,
  Check,
  X,
  Brain,
} from 'lucide-react';

/**
 * WaariPanel — Threat assessment with KPI hero.
 *
 * Design follows Linear/Stripe/Mercury patterns:
 * - KPI hero: one big number (waari score) at top
 * - Color = state only (emerald/amber/red)
 * - Quiet chrome: no borders, background shifts for grouping
 * - Tabular numerals: monospace for all data
 * - Trust through visual calm
 */

function waariLabel(score: number): string {
  if (score >= 70) return 'HIGH RISK';
  if (score >= 40) return 'ELEVATED';
  return 'SECURE';
}

/**
 * 24-bar activity strip (one bar per UTC hour, height = relative activity).
 * Purely presentational — the data is already aggregate (0..100) from the
 * server; no coordinates or identifiers are involved.
 */
function HourActivityStrip({
  activity,
  activeHours,
}: {
  activity: number[];
  activeHours: [number, number] | null;
}) {
  const max = Math.max(...activity, 1);
  return (
    <div className="flex items-end gap-[2px] h-8" title="Activity by hour of day (UTC)">
      {activity.map((v, h) => {
        const isActive = activeHours && h >= activeHours[0] && h <= activeHours[1];
        return (
          <div
            key={h}
            className={cn('flex-1 rounded-sm', isActive ? 'bg-sky-400/70' : 'bg-sky-400/25')}
            style={{ height: `${Math.max(8, Math.round((v / max) * 100))}%` }}
          />
        );
      })}
    </div>
  );
}

const HUMAN_LABELS = ['confirmed_theft', 'false_alarm', 'not_me', 'legit_travel'] as const;

type HumanLabel = (typeof HUMAN_LABELS)[number];

export function WaariPanel() {
  const { devices, selectedDeviceId, latestLocation } = useStore();
  const device = devices.find((d) => d.id === selectedDeviceId);
  const { toast } = useToast();

  // ─── Waari asks: theft-class incidents awaiting a verdict ───────────
  const [asks, setAsks] = useState<WaariAsk[]>([]);
  const [answering, setAnswering] = useState<number | null>(null);

  const loadAsks = useCallback(async () => {
    try {
      const res = await getAPI().getWaariAsks();
      setAsks(res.asks);
    } catch {
      // Asks are advisory; never let a failed fetch break the panel.
    }
  }, []);

  useEffect(() => {
    loadAsks();
  }, [loadAsks]);

  // ─── Waari baseline: what the engine has learned (Stage B) ──────────
  const [baseline, setBaseline] = useState<WaariBaseline | null>(null);

  useEffect(() => {
    let cancelled = false;
    setBaseline(null);
    if (!device) return;
    getAPI()
      .getWaariBaseline(device.id)
      .then((b) => {
        if (!cancelled) setBaseline(b);
      })
      .catch(() => {
        // 404 = nothing learned yet (flag off / still warming). Absence is
        // normal, not an error — the section simply doesn't render.
      });
    return () => {
      cancelled = true;
    };
  }, [device]);

  const answerAsk = useCallback(
    async (ask: WaariAsk, label: HumanLabel) => {
      setAnswering(ask.alert_id);
      try {
        await getAPI().submitWaariFeedback(ask.device_id, label, ask.alert_id);
        setAsks((prev) => prev.filter((a) => a.alert_id !== ask.alert_id));
        toast(
          label === 'false_alarm' || label === 'not_me'
            ? 'Marked as false alarm'
            : 'Verdict recorded',
          'success',
        );
      } catch (err) {
        toast(err instanceof Error ? err.message : 'Could not record your answer', 'error');
      } finally {
        setAnswering(null);
      }
    },
    [toast],
  );

  // ─── Empty state: no device selected ─────────────────────────────
  if (!device) {
    return (
      <div className="flex flex-col items-center justify-center py-16 px-6 text-center">
        <div className="mag-empty-icon w-14 h-14">
          <Shield size={24} className="text-mag-text-muted" />
        </div>
        <div className="mag-empty-head">No device selected</div>
        <div className="mag-empty-sub">
          Select a device to view its threat assessment and security status.
        </div>
      </div>
    );
  }

  const score = device.waari_score;
  const isStolen = device.is_stolen;
  const isHighRisk = score >= 70 || isStolen;
  const isElevated = score >= 40 && !isHighRisk;

  return (
    <div className="p-4 space-y-4">
      {/* ═══ KPI Hero — One Big Number ═══ */}
      <div
        className={cn(
          'rounded-2xl p-5 text-center border transition-all duration-200',
          isStolen
            ? 'bg-red-500/10 border-red-500/20'
            : isHighRisk
              ? 'bg-red-500/8 border-red-500/15'
              : isElevated
                ? 'bg-amber-500/8 border-amber-500/15'
                : 'bg-emerald-500/8 border-emerald-500/15',
        )}
      >
        {/* Status label */}
        <div className="flex items-center justify-center gap-2 mb-3">
          {isStolen ? (
            <AlertTriangle size={14} className="text-red-400" />
          ) : isHighRisk ? (
            <Shield size={14} className="text-red-400" />
          ) : (
            <ShieldCheck size={14} className="text-emerald-400" />
          )}
          <span
            className={cn(
              'text-[11px] font-mono font-bold uppercase tracking-[0.2em]',
              isStolen
                ? 'text-red-400'
                : isHighRisk
                  ? 'text-red-400'
                  : isElevated
                    ? 'text-amber-400'
                    : 'text-emerald-400',
            )}
          >
            {isStolen ? 'STOLEN' : waariLabel(score)}
          </span>
        </div>

        {/* The Number — largest type on the page */}
        <div
          className={cn(
            'font-mono text-5xl font-bold tabular-nums leading-none mb-2',
            isStolen
              ? 'text-red-400'
              : isHighRisk
                ? 'text-red-400'
                : isElevated
                  ? 'text-amber-400'
                  : 'text-emerald-400',
          )}
        >
          {score}
        </div>

        {/* Score bar */}
        <div
          className="h-1.5 rounded-full overflow-hidden mx-auto max-w-[160px]"
          style={{ background: 'rgba(31,41,55,0.5)' }}
        >
          <div
            className="h-full rounded-full transition-all duration-700"
            style={{
              width: `${Math.min(score, 100)}%`,
              background: isStolen
                ? '#ef4444'
                : isHighRisk
                  ? 'rgba(239,68,68,0.7)'
                  : isElevated
                    ? '#f59e0b'
                    : '#10b981',
            }}
          />
        </div>

        {/* Sub-label */}
        <div className="text-[11px] font-mono text-mag-text-muted uppercase tracking-wider mt-2">
          Waari Score
        </div>
      </div>

      {/* ═══ Device Stats — Tabular Numerals ═══ */}
      <div className="grid grid-cols-2 gap-2">
        {[
          { icon: Battery, label: 'Battery', value: `${latestLocation?.battery_percent ?? '—'}%` },
          {
            icon: Wifi,
            label: 'Speed',
            value: latestLocation?.speed ? `${(latestLocation.speed * 3.6).toFixed(1)} km/h` : '—',
          },
          {
            icon: MapPin,
            label: 'Accuracy',
            value: `±${latestLocation?.accuracy?.toFixed(0) ?? '—'}m`,
          },
          { icon: Clock, label: 'Last Seen', value: relativeTime(device.last_seen) },
        ].map((stat) => (
          <div key={stat.label} className="mag-stat-tile">
            <div className="mag-stat flex items-center gap-1.5 mb-1.5">
              <stat.icon size={12} className="text-mag-text-muted" />
              <span className="mag-stat-label">{stat.label}</span>
            </div>
            <span className="mag-stat-value">{stat.value}</span>
          </div>
        ))}
      </div>

      {/* ═══ Waari Asks — "Was this you?" ═══ */}
      {asks.length > 0 && (
        <div className="space-y-2">
          {asks.map((ask) => (
            <div
              key={ask.alert_id}
              className="rounded-2xl border border-amber-500/20 bg-amber-500/5 p-4 animate-fade-in"
            >
              <div className="flex items-center gap-2 mb-2">
                <MessageCircleQuestion size={14} className="text-amber-400" />
                <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-amber-400">
                  Was this you?
                </span>
                <span className="text-[11px] font-mono text-mag-text-muted ml-auto">
                  {relativeTime(ask.first_sent_at)}
                </span>
              </div>
              <div className="text-[11px] font-mono text-mag-text-muted mb-3">
                {ask.device_alias || ask.device_model || ask.device_id} · {ask.alert_type}
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() => answerAsk(ask, 'false_alarm')}
                  disabled={answering === ask.alert_id}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-mono font-bold uppercase tracking-wider bg-emerald-500/15 text-emerald-400 hover:bg-emerald-500/25 disabled:opacity-50 transition-colors"
                >
                  <X size={12} />
                  False alarm
                </button>
                <button
                  onClick={() => answerAsk(ask, 'not_me')}
                  disabled={answering === ask.alert_id}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-mono font-bold uppercase tracking-wider bg-amber-500/15 text-amber-400 hover:bg-amber-500/25 disabled:opacity-50 transition-colors"
                >
                  <Check size={12} />
                  Not me
                </button>
                <button
                  onClick={() => answerAsk(ask, 'legit_travel')}
                  disabled={answering === ask.alert_id}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-mono font-bold uppercase tracking-wider bg-sky-500/15 text-sky-400 hover:bg-sky-500/25 disabled:opacity-50 transition-colors"
                >
                  <Check size={12} />
                  Traveling
                </button>
                <button
                  onClick={() => answerAsk(ask, 'confirmed_theft')}
                  disabled={answering === ask.alert_id}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-mono font-bold uppercase tracking-wider bg-red-500/15 text-red-400 hover:bg-red-500/25 disabled:opacity-50 transition-colors"
                >
                  <AlertTriangle size={12} />
                  Confirm theft
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ═══ What Waari Has Learned — Stage B transparency ═══ */}
      {baseline && baseline.available && (
        <div className="rounded-2xl border border-sky-500/15 bg-sky-500/5 p-4">
          <div className="flex items-center gap-2 mb-1">
            <Brain size={14} className="text-sky-400" />
            <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-sky-400">
              What Waari has learned
            </span>
            <span className="text-[11px] font-mono text-mag-text-muted ml-auto">
              {baseline.sample_count} signals
            </span>
          </div>
          {!baseline.warmed ? (
            <div className="text-[11px] font-mono text-mag-text-muted">
              Still learning this device's routine ({baseline.sample_count} signals so far) —
              deviation detection starts once it knows the pattern.
            </div>
          ) : (
            <div className="space-y-3">
              <HourActivityStrip
                activity={baseline.hour_activity}
                activeHours={baseline.active_hours}
              />
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {baseline.active_hours && (
                  <span className="text-[11px] font-mono text-mag-text-muted">
                    {`Usually active ${String(baseline.active_hours[0]).padStart(2, '0')}:00–${String(
                      baseline.active_hours[1],
                    ).padStart(2, '0')}:00`}
                  </span>
                )}
                {baseline.usual_speed_kmh != null && (
                  <span className="text-[11px] font-mono text-mag-text-muted">
                    Usual speed {baseline.usual_speed_kmh} km/h
                  </span>
                )}
                {baseline.usual_dispersion_km != null && (
                  <span className="text-[11px] font-mono text-mag-text-muted">
                    Roams ±{baseline.usual_dispersion_km} km
                  </span>
                )}
                <span className="text-[11px] font-mono text-mag-text-muted">
                  {baseline.known_places} familiar place{baseline.known_places === 1 ? '' : 's'}
                </span>
                {baseline.charging_hours.length > 0 && (
                  <span className="text-[11px] font-mono text-mag-text-muted">
                    Charges overnight
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* ═══ Stolen Alert — Exception-First ═══ */}
      {isStolen && (
        <div className="mag-danger-block animate-fade-in">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-red-500/15 flex items-center justify-center">
              <AlertTriangle size={16} className="text-red-400" />
            </div>
            <div>
              <div className="text-[11px] font-mono text-red-400 font-bold uppercase tracking-wider">
                Device Stolen
              </div>
              <div className="text-[11px] font-mono text-mag-text-muted mt-0.5">
                All tracking data is being logged for evidence.
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
