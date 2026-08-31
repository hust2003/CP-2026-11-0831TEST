import { useAppStore } from '../useAppStore';

describe('useAppStore', () => {
  beforeEach(() => {
    useAppStore.getState().reset();
  });

  it('starts with prepare tab active', () => {
    expect(useAppStore.getState().activeTab).toBe('prepare');
  });

  it('switches tab via setTab', () => {
    useAppStore.getState().setTab('plan');
    expect(useAppStore.getState().activeTab).toBe('plan');
  });

  it('selects pareto point', () => {
    useAppStore.getState().selectParetoPoint(3);
    expect(useAppStore.getState().selectedParetoIdx).toBe(3);
  });
});
