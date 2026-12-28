import { createContext, useContext } from 'react'

export function createHeaderMetaStore() {
  let current = null
  const listeners = new Set()
  return {
    active: true,
    getSnapshot: () => current,
    subscribe: (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    setMeta: (next) => {
      current = next
      listeners.forEach((listener) => listener())
    },
  }
}

export const HeaderMetaContext = createContext({
  active: false,
  getSnapshot: () => null,
  subscribe: () => () => {},
  setMeta: () => {},
})

export function useHeaderMeta() {
  return useContext(HeaderMetaContext)
}
