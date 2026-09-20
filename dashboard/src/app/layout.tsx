import type { Metadata, Viewport } from 'next';
import localFont from 'next/font/local';
import 'leaflet/dist/leaflet.css';
import './globals.css';
import SkipNav from '@/components/ui/SkipNav';
import FocusIndicator from '@/components/ui/FocusIndicator';

// Self-hosted (OFL, latin subset, variable weight range). These were previously
// fetched from Google Fonts at BUILD time, so a network hiccup on fonts.gstatic.com
// failed the entire production build — which happened on 2026-09-20 and made a
// deploy look like a code failure. The files live in src/app/fonts/.
const inter = localFont({
  src: './fonts/Inter-latin.woff2',
  weight: '100 900',
  style: 'normal',
  display: 'swap',
  variable: '--font-inter',
});

const jetbrainsMono = localFont({
  src: './fonts/JetBrainsMono-latin.woff2',
  weight: '400 700',
  style: 'normal',
  display: 'swap',
  variable: '--font-jetbrains',
});

export const metadata: Metadata = {
  title: 'MAGNEETAR — Protect What You Own. Stay Close to Who You Love.',
  description:
    'Anti-theft tracking for Android. When your phone is stolen, it keeps reporting its location, captures evidence, and lets you lock it remotely. Built for Africa.',
  keywords: [
    'anti-theft',
    'device tracking',
    'gps tracker',
    'smartphone security',
    'theft recovery',
    'phone theft Nigeria',
    'anti theft app Africa',
    'track stolen phone Nigeria',
    'phone tracking app',
    'stolen phone recovery',
    'anti theft Android',
    'Magneetar',
  ],
  openGraph: {
    title: 'MAGNEETAR — Protect What You Own. Stay Close to Who You Love.',
    description:
      'Anti-theft tracking for Android. When your phone is stolen, it keeps reporting its location, captures evidence, and lets you lock it remotely.',
    type: 'website',
  },
  icons: {
    icon: '/favicon.svg',
  },
};

export const viewport: Viewport = {
  themeColor: '#030712',
  width: 'device-width',
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
        <meta name="application-name" content="MAGNEETAR" />
        <link rel="manifest" href="/manifest.json" />
      </head>
      <body
        className={`bg-mag-bg text-mag-text min-h-screen antialiased ${inter.variable} ${jetbrainsMono.variable}`}
      >
        {/* WCAG 2.4.1: Skip navigation for keyboard users */}
        <SkipNav />
        {/* WCAG 2.4.7/2.4.11: Focus indicators + target size + reduced motion */}
        <FocusIndicator />
        <script
          dangerouslySetInnerHTML={{
            __html: `
              if ('serviceWorker' in navigator) {
                window.addEventListener('load', () => {
                  navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).then((registration) => {
                    console.log('SW registered:', registration.scope);
                  }).catch((error) => {
                    console.log('SW registration failed:', error);
                  });
                });
              }
            `,
          }}
        />
        <main id="main-content" tabIndex={-1}>
          {children}
        </main>
      </body>
    </html>
  );
}
