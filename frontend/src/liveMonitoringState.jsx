import { createContext, useCallback, useContext, useRef, useState } from 'react'

const LiveMonitoringStateContext = createContext(null)

function createCameraState() {
  return {
    cameras: [],
    selectedCam: '',
    session: null,
    previewStatuses: {},
    tileZones: {},
  }
}

function createGlobalLiveState() {
  return {
    cameras: [],
    zonesByCamera: {},
    batches: [],
    baskets: [],
    process: null,
    timeline: [],
    report: null,
    records: null,
    selectedBatchId: '',
    batchDetail: null,
    selectedBasketId: '',
    basketDetail: null,
  }
}

export function LiveMonitoringStateProvider({ children }) {
  const [cameraState, setCameraState] = useState(createCameraState)
  const [globalState, setGlobalState] = useState(createGlobalLiveState)
  const globalRefreshInFlight = useRef(false)

  const updateCameraState = useCallback((field, valueOrUpdater) => {
    setCameraState(previous => {
      const value = typeof valueOrUpdater === 'function'
        ? valueOrUpdater(previous[field])
        : valueOrUpdater
      return Object.is(value, previous[field]) ? previous : { ...previous, [field]: value }
    })
  }, [])

  const updateGlobalState = useCallback((field, valueOrUpdater) => {
    setGlobalState(previous => {
      const value = typeof valueOrUpdater === 'function'
        ? valueOrUpdater(previous[field])
        : valueOrUpdater
      return Object.is(value, previous[field]) ? previous : { ...previous, [field]: value }
    })
  }, [])

  return (
    <LiveMonitoringStateContext.Provider value={{
      cameraState,
      updateCameraState,
      globalState,
      updateGlobalState,
      globalRefreshInFlight,
    }}>
      {children}
    </LiveMonitoringStateContext.Provider>
  )
}

export function useLiveMonitoringState() {
  const context = useContext(LiveMonitoringStateContext)
  if (!context) {
    throw new Error('useLiveMonitoringState must be used within LiveMonitoringStateProvider')
  }
  return context
}
