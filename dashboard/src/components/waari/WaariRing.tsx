'use client';

import { useEffect, useState } from 'react';
import { AlertTriangle, Brain } from 'lucide-react';

interface WaariRingProps {
  score: number; // 0-100
  threatLevel: string;
  anomalies?: string[];
}

function getScoreColor(score: number): string {
  if (score <= 30) return '#22C55E'; // Green - SAFE
  if (score <= 60) return '#F59E0B'; // Amber - ELEVATED
  if (score <= 80) return '#F97316'; // Orange - HIGH
  return '#EF4444'; // Red - CRITICAL
}

function getScoreBg(score: number): string {
  if (score <= 30) return 'rgba(34,197,94,0.08)';
  if (score <= 60) return 'rgba(245,158,11,0.08)';
  if (score <= 80) return 'rgba(249,115,22,0.08)';
  return 'rgba(239,68,68,0.08)';
}

function getThreatLabel(level: string): string {
  switch (level) {
    case 'SAFE':
      return 'SAFE';
    case 'ELEVATED':
      return 'ELEVATED';
    case 'HIGH':
      return 'HIGH';
    case 'CRITICAL':
      return 'CRITICAL';
    default:
      return 'UNKNOWN';
  }
}

export function WaariRing({ score, threatLevel, anomalies = [] }: WaariRingProps) {
  const [animatedScore, setAnimatedScore] = useState(0);
  const color = getScoreColor(score);
  const circumference = 2 * Math.PI * 45;
  const strokeDashoffset = circumference - (animatedScore / 100) * circumference;

  useEffect(() => {
    const timer = setTimeout(() => {
      setAnimatedScore(score);
    }, 100);
    return () => clearTimeout(timer);
  }, [score]);

  return (
    <div className="flex flex-col items-center">
      {/* Ring SVG */}
      <div className="relative">
        <svg width="120" height="120" viewBox="0 0 100 100">
          {/* Background circle */}
          <circle cx="50" cy="50" r="45" fill="none" stroke="rgba(42,42,56,0.5)" strokeWidth="8" />
          {/* Progress circle */}
          <circle
            cx="50"
            cy="50"
            r="45"
            fill="none"
            stroke={color}
            strokeWidth="8"
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={strokeDashoffset}
            transform="rotate(-90 50 50)"
            style={{
              transition: 'stroke-dashoffset 1s ease-out, stroke 0.5s ease',
              filter: `drop-shadow(0 0 8px ${color}40)`,
            }}
          />
          {/* Score text */}
          <text
            x="50"
            y="44"
            textAnchor="middle"
            fill={color}
            fontSize="26"
            fontWeight="bold"
            fontFamily="'JetBrains Mono', monospace"
          >
            {animatedScore}
          </text>
          <text
            x="50"
            y="60"
            textAnchor="middle"
            fill="rgba(152,152,168,0.5)"
            fontSize="8"
            fontFamily="'JetBrains Mono', monospace"
            fontWeight="bold"
          >
            THREAT SCORE
          </text>
        </svg>

        {/* Glow effect */}
        <div
          className="absolute inset-0 rounded-full"
          style={{
            background: `radial-gradient(circle, ${color}20 0%, transparent 70%)`,
            animation: score > 60 ? 'pulse 2s infinite' : 'none',
          }}
        />
      </div>

      {/* Threat Level Badge */}
      <div
        className="mt-2.5 px-3 py-1 rounded-lg font-mono text-[11px] font-bold uppercase tracking-widest"
        style={{
          color: color,
          backgroundColor: getScoreBg(score),
          border: `1px solid ${color}30`,
        }}
      >
        {getThreatLabel(threatLevel)}
      </div>

      {/* Anomalies List — rule-based signals (amber) vs learned baseline
          signals (sky, Stage C fusion: anomaly strings prefixed "learned:") */}
      {(() => {
        const ruleAnomalies = anomalies.filter((a) => !a.startsWith('learned:'));
        const learnedAnomalies = anomalies.filter((a) => a.startsWith('learned:'));
        const shownLearned = learnedAnomalies.slice(0, Math.max(0, 5 - ruleAnomalies.length));
        if (anomalies.length === 0) return null;
        return (
          <div className="mt-4 w-full max-w-[200px]">
            {ruleAnomalies.length > 0 && (
              <>
                <div className="text-[11px] font-mono text-mag-text-dim uppercase tracking-wider mb-1.5 font-bold">
                  Anomalies Detected
                </div>
                <div className="space-y-1">
                  {ruleAnomalies.slice(0, 5).map((anomaly, idx) => (
                    <div
                      key={idx}
                      className="flex items-start gap-1.5 text-[11px] font-mono text-mag-warning bg-mag-warning/8 border border-mag-warning/15 rounded-lg px-2.5 py-1.5 font-bold"
                    >
                      <AlertTriangle size={12} className="shrink-0 mt-0.5" aria-hidden="true" />
                      {anomaly}
                    </div>
                  ))}
                </div>
              </>
            )}
            {shownLearned.length > 0 && (
              <>
                <div className="text-[11px] font-mono text-sky-400 uppercase tracking-wider mb-1.5 font-bold">
                  Learned Signals
                </div>
                <div className="space-y-1">
                  {shownLearned.map((anomaly, idx) => (
                    <div
                      key={idx}
                      className="flex items-start gap-1.5 text-[11px] font-mono text-sky-300 bg-sky-400/8 border border-sky-400/15 rounded-lg px-2.5 py-1.5 font-bold"
                    >
                      <Brain size={12} className="shrink-0 mt-0.5" aria-hidden="true" />
                      {anomaly.replace(/^learned:\s*/, '')}
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        );
      })()}
    </div>
  );
}
