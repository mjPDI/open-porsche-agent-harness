import { render, type RenderOptions } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { PorscheDesignSystemProvider } from '@porsche-design-system/components-react'
import type { ReactElement } from 'react'

interface CustomRenderOptions extends Omit<RenderOptions, 'wrapper'> {
  initialEntries?: string[]
}

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  })
}

export function renderWithProviders(
  ui: ReactElement,
  { initialEntries = ['/ui/'], ...options }: CustomRenderOptions = {},
) {
  const queryClient = createTestQueryClient()

  function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <PorscheDesignSystemProvider>
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={initialEntries} basename="/ui">
            {children}
          </MemoryRouter>
        </QueryClientProvider>
      </PorscheDesignSystemProvider>
    )
  }

  return { ...render(ui, { wrapper: Wrapper, ...options }), queryClient }
}

export { renderWithProviders as render }
