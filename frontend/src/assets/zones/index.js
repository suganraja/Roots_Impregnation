export { Layers } from '../icons/index.js'

export const ZONE_DEFINITIONS = [
  { id: 'Z1', name: 'VIP Tank', short: 'VIP', capacity: 2, camera: 'CAM-01', isAlternative: false },
  { id: 'Z2', name: 'Drain Tank 1', short: 'Drain 1', capacity: 1, camera: 'CAM-01', isAlternative: false },
  { id: 'Z3', name: 'Drain Tank 2', short: 'Drain 2', capacity: 1, camera: 'CAM-02', isAlternative: false },
  { id: 'Z4', name: 'Cold Water 1', short: 'Cold 1', capacity: 1, camera: 'CAM-03', isAlternative: false },
  { id: 'Z5', name: 'Hot Water 1', short: 'Hot 1', capacity: 1, camera: 'CAM-04', isAlternative: false },
  { id: 'Z6', name: 'Cold Water 2', short: 'Cold 2', capacity: 1, camera: 'CAM-05', isAlternative: true },
  { id: 'Z7', name: 'Hot Water 2', short: 'Hot 2', capacity: 1, camera: 'CAM-05', isAlternative: true },
]

export const MAIN_PROCESS_ZONE_IDS = ['Z1', 'Z2', 'Z3', 'Z4', 'Z5']
export const ALTERNATIVE_ROUTE_ZONE_IDS = ['Z6', 'Z7']
export const WATER_MONITORED_ZONE_IDS = ['Z1', 'Z4', 'Z5', 'Z6', 'Z7']
