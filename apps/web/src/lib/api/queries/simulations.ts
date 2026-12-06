import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys } from '@/lib/query-keys';

export type SimulationResponse = components['schemas']['SimulationResponse'];
export type SimulationSettings = components['schemas']['SimulationSettings'];
export type SimulationResult = components['schemas']['SimulationResultResponse'];
export type AlphaResponse = components['schemas']['AlphaResponse'];

export type CreateSimulationInput = {
  alpha_id: number;
  start_date: string;
  end_date: string;
  settings: SimulationSettings;
};

const TRANG_THAI_CUOI = ['completed', 'failed', 'cancelled'];

const NHIP_HOI_LAI_MS = 1000;

export function useCreateAlpha() {
  return useMutation({
    mutationFn: (input: { name: string; raw_code: string; settings?: SimulationSettings }) =>
      api
        .POST('/api/v1/alphas/', {
          body: {
            ...input,
            tags: [],
          },
        })
        .then(unwrap),
  });
}

export function useUpdateAlpha() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { alphaId: number; name?: string; tags?: string[] }) =>
      api
        .PATCH('/api/v1/alphas/{alpha_id}', {
          params: { path: { alpha_id: input.alphaId } },
          body: { name: input.name, tags: input.tags },
        })
        .then(unwrap),
    onSuccess: (_d, input) => {
      void qc.invalidateQueries({ queryKey: queryKeys.alphas.detail(input.alphaId) });
    },
  });
}

export function useCreateSimulation() {
  return useMutation({
    mutationFn: (input: CreateSimulationInput) =>
      api
        .POST('/api/v1/simulations/', {
          body: {
            ...input,
            universe: input.settings.universe,
          },
        })
        .then(unwrap),
  });
}

export function useSimulationStatus(simulationId: number | null) {
  return useQuery({
    queryKey: queryKeys.simulations.detail(simulationId ?? 0),
    enabled: simulationId !== null,
    queryFn: () =>
      api
        .GET('/api/v1/simulations/{simulation_id}', {
          params: { path: { simulation_id: simulationId as number } },
        })
        .then(unwrap),
    refetchInterval: (query) => {
      const s = (query.state.data as SimulationResponse | undefined)?.status;
      return s && TRANG_THAI_CUOI.includes(s) ? false : NHIP_HOI_LAI_MS;
    },
  });
}

export function useSimulationResult(
  simulationId: number | null,
  enabled: boolean,
  pollRequestId?: string | null,
) {
  return useQuery({
    queryKey: queryKeys.simulations.result(simulationId ?? 0),
    enabled: enabled && simulationId !== null,
    queryFn: () =>
      api
        .GET('/api/v1/simulations/{simulation_id}/result', {
          params: { path: { simulation_id: simulationId as number } },
        })
        .then(unwrap),
    refetchInterval: (query) => {
      if (!pollRequestId) return false;
      const data = query.state.data as SimulationResult | undefined;
      if (data?.self_correlation_request_id === pollRequestId) return false;
      return NHIP_HOI_LAI_MS;
    },
  });
}

export type SelfCorrelationRequest = { commit: boolean };
export type SelfCorrelationDispatch = { request_id: string };

export const SELF_CORRELATION_POLL_TIMEOUT_TICKS = 30;

export function useTriggerSelfCorrelation() {
  return useMutation({
    mutationFn: (input: { simulationId: number; commit: boolean }) =>
      api
        .POST('/api/v1/simulations/{simulation_id}/self-correlation', {
          params: { path: { simulation_id: input.simulationId } },
          body: { commit: input.commit },
        })
        .then(unwrap) as Promise<SelfCorrelationDispatch>,
  });
}


export function useCancelSimulation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (simulationId: number) =>
      api
        .PATCH('/api/v1/simulations/{simulation_id}/cancel', {
          params: { path: { simulation_id: simulationId } },
        })
        .then(unwrap),
    onSuccess: (_d, simulationId) => {
      void qc.invalidateQueries({ queryKey: queryKeys.simulations.detail(simulationId) });
    },
  });
}
