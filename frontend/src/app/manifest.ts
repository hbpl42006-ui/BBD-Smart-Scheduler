import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'BBD Smart Scheduler', short_name: 'Smart Scheduler',
    description: 'University timetable scheduling for BBD University, School of Engineering.',
    start_url: '/', display: 'standalone', background_color: '#ffffff', theme_color: '#1e3a8a',
    icons: [
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
  };
}
