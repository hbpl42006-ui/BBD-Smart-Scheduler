import AsyncStorage from '@react-native-async-storage/async-storage';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { api } from '@/lib/client';
import type { UpdatesPage } from '@/lib/changes';
import type { BrowseKind, BrowseOptions, BrowseTimetable, BrowseWorkload, PageResponse, TemporaryResponse } from './types';

// Only timetable data is cached on the device (no tokens), so the last timetable still shows offline.
type Cached<T> = { data: T; savedAt: number };

function useCached<T>(key: string) {
  const [cached, setCached] = useState<Cached<T> | null>(null);
  useEffect(() => { AsyncStorage.getItem(key).then(text => { if (text) setCached(JSON.parse(text)); }).catch(() => undefined); }, [key]);
  return cached;
}

async function fetchAndKeep<T>(key: string, path: string): Promise<T> {
  const { data } = await api.get<T>(path);
  AsyncStorage.setItem(key, JSON.stringify({ data, savedAt: Date.now() })).catch(() => undefined);
  return data;
}

function useCachedQuery<T>(name: string, path: string, enabled = true) {
  const key = `cache:${name}`;
  const cached = useCached<T>(key);
  const query = useQuery({ queryKey: [name], queryFn: () => fetchAndKeep<T>(key, path), enabled });
  const fromCache = !query.data && !!cached;
  return {
    ...query,
    data: query.data ?? cached?.data,
    fromCache,                                         // showing the saved copy (offline or still loading)
    savedAt: query.data ? query.dataUpdatedAt : cached?.savedAt,
  };
}

// Personal data only for people linked to a Faculty record (staff without one never ask for it).
export const useMyPage = (enabled = true) => useCachedQuery<PageResponse>('my-page', '/faculty-timetable-page/me/', enabled);
export const useMyTemporary = (enabled = true) => useCachedQuery<TemporaryResponse>('my-temporary', '/faculty-timetable-page/me/temporary/', enabled);

// Browse (HOD, Dean, Timetable Coordinator, Super Admin). Read only, never saved on the phone.
export const useBrowseOptions = (enabled: boolean) =>
  useQuery({ queryKey: ['browse-options'], enabled, queryFn: async () => (await api.get<BrowseOptions>('/browse/options/')).data });
export const useBrowseWorkload = (enabled: boolean) =>
  useQuery({ queryKey: ['browse-workload'], enabled, queryFn: async () => (await api.get<BrowseWorkload>('/browse/workload/')).data });
export const useBrowseTimetable = (kind: BrowseKind, id: string | null) =>
  useQuery({ queryKey: ['browse-timetable', kind, id], enabled: !!id,
    queryFn: async () => (await api.get<BrowseTimetable>('/browse/timetable/', { params: { kind, id } })).data });
export const CACHE_KEYS = ['cache:my-page', 'cache:my-temporary'];

// Timetable change notices (the Updates tab). Read from the server each time; the server only returns my own.
export const UPDATES_KEY = ['timetable-updates'];
export const UNREAD_UPDATES_KEY = ['timetable-updates-unread'];

export function useTimetableUpdates(enabled = true) {
  return useQuery({ queryKey: UPDATES_KEY, enabled, queryFn: async () => (await api.get<UpdatesPage>('/notifications/?kind=timetable')).data });
}

export function useUnreadUpdates(enabled = true) {
  return useQuery({
    queryKey: UNREAD_UPDATES_KEY, enabled, refetchInterval: 5 * 60 * 1000,
    queryFn: async () => (await api.get<{ count: number }>('/notifications/unread-count/?kind=timetable')).data.count,
  });
}

export function useMarkUpdateRead() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => (await api.post(`/notifications/${id}/read/`)).data,
    onMutate: id => {
      client.setQueryData<UpdatesPage>(UPDATES_KEY, page => page && { ...page, results: page.results.map(item => item.id === id ? { ...item, is_read: true } : item) });
      client.setQueryData<number>(UNREAD_UPDATES_KEY, count => Math.max((count ?? 1) - 1, 0));
    },
    onSettled: () => { void client.invalidateQueries({ queryKey: UNREAD_UPDATES_KEY }); },
  });
}
