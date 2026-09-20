'use client';

import { cn } from '@/lib/utils';
import { Globe } from 'lucide-react';

interface CoordDisplayProps {
  lat: number;
  lng: number;
}

export function CoordDisplay({ lat, lng }: CoordDisplayProps) {
  return (
    <div className="bg-mag-surface/30 border border-mag-border/30 rounded-xl p-4">
      <div className="text-[11px] font-mono text-mag-text-dim uppercase tracking-wider font-bold flex items-center gap-1.5 mb-3">
        <Globe size={12} className="text-mag-primary" aria-hidden="true" />
        Coordinates
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div className="bg-mag-bg/40 border border-mag-border/30 rounded-lg p-3">
          <div className="font-mono text-mag-primary text-sm font-bold tracking-tight">
            {lat.toFixed(6)}
          </div>
          <div className="text-[11px] font-mono text-mag-text-dim mt-0.5 font-bold">Latitude</div>
        </div>
        <div className="bg-mag-bg/40 border border-mag-border/30 rounded-lg p-3">
          <div className="font-mono text-mag-primary text-sm font-bold tracking-tight">
            {lng.toFixed(6)}
          </div>
          <div className="text-[11px] font-mono text-mag-text-dim mt-0.5 font-bold">Longitude</div>
        </div>
      </div>
    </div>
  );
}
