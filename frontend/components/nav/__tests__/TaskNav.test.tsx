import { render, screen, fireEvent } from '@testing-library/react';
import { TaskNav } from '../TaskNav';
import { useAppStore } from '@/store/useAppStore';

jest.mock('next/navigation', () => ({
  usePathname: () => '/',
  useRouter: () => ({ push: jest.fn() }),
}));

describe('TaskNav', () => {
  it('renders 5 workflow tabs', () => {
    render(<TaskNav variant="desktop" />);
    expect(screen.getByText('准备')).toBeInTheDocument();
    expect(screen.getByText('拓扑')).toBeInTheDocument();
    expect(screen.getByText('求解')).toBeInTheDocument();
    expect(screen.getByText('方案')).toBeInTheDocument();
    expect(screen.getByText('校验')).toBeInTheDocument();
  });

  it('renders 4 view tabs', () => {
    render(<TaskNav variant="desktop" />);
    expect(screen.getByText('数据')).toBeInTheDocument();
    expect(screen.getByText('优化')).toBeInTheDocument();
    expect(screen.getByText('仪表盘')).toBeInTheDocument();
    expect(screen.getByText('MPC')).toBeInTheDocument();
  });

  it('highlights active workflow tab', () => {
    useAppStore.setState({ activeTab: 'plan' });
    render(<TaskNav variant="desktop" />);
    const activeButton = screen.getByText('方案').closest('button');
    expect(activeButton).toHaveAttribute('data-state', 'active');
  });

  it('switches tab on click', () => {
    render(<TaskNav variant="desktop" />);
    fireEvent.click(screen.getByText('校验'));
    expect(useAppStore.getState().activeTab).toBe('validate');
  });
});
