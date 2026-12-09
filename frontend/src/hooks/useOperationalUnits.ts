import { useEffect, useState } from 'react'
import { operationalUnitsApi } from '@/api'
import type { OperationalUnit } from '@/api/types'

/** Loads operational units sorted by sort_order and auto-refreshes when units change. */
export function useOperationalUnits() {
  const [units, setUnits] = useState<OperationalUnit[]>([])

  useEffect(() => {
    let active = true
    const load = () => {
      operationalUnitsApi
        .list()
        .then((list) => {
          if (active) {
            setUnits(
              [...list].sort((a, b) => a.sort_order - b.sort_order || a.code.localeCompare(b.code))
            )
          }
        })
        .catch(() => {})
    }
    load()
    window.addEventListener('atc:operational-units-changed', load)
    return () => {
      active = false
      window.removeEventListener('atc:operational-units-changed', load)
    }
  }, [])

  return units
}
