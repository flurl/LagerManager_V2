<template>
  <div>
    <v-row class="mb-2" align="center">
      <v-col>
        <v-btn-toggle v-model="movementType" mandatory>
          <v-btn value="delivery">Lieferungen</v-btn>
          <v-btn value="consumption">Verbräuche</v-btn>
        </v-btn-toggle>
      </v-col>
      <v-col cols="auto">
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openNew">
          Neu <v-hotkey keys="alt+n" inline variant="flat" class="ml-2" />
        </v-btn>
        <v-btn class="ml-2" prepend-icon="mdi-download" @click="exportCsvAction">CSV</v-btn>
      </v-col>
    </v-row>

    <v-row dense class="mb-2">
      <v-col cols="2">
        <v-autocomplete v-model="filterPartner" :items="partnerOptions" label="Partner" clearable density="compact"
          hide-details />
      </v-col>
      <v-col cols="4">
        <v-autocomplete v-model="filterArticles" :items="warehouseArticles" multiple chips closable-chips
          item-title="article_name" item-value="article" label="Artikel" clearable density="compact" hide-details />
      </v-col>
      <v-col cols="3">
        <v-text-field v-model="filterComment" label="Kommentar" clearable density="compact" hide-details />
      </v-col>
      <v-col cols="3" class="d-flex align-center">
        <v-text-field v-model="filterFlagDate" label="Flagged" type="date" clearable density="compact"
          hide-details :disabled="filterFlagMode === 'none'" />
        <v-btn-toggle v-model="filterFlagMode" mandatory density="compact" variant="outlined" divided class="ml-2">
          <v-btn value="before" size="small">Vor</v-btn>
          <v-btn value="after" size="small">Nach</v-btn>
          <v-btn value="none" size="small">Ohne</v-btn>
        </v-btn-toggle>
      </v-col>
    </v-row>

    <v-data-table :headers="headers" :items="filteredMovements" :loading="loading" density="compact"
      :items-per-page="100" :sort-by="[{ key: 'date', order: 'desc' }]" @click:row="(_, { item }) => openDetail(item)">
      <template #item="{ item, columns }">
        <tr class="v-data-table__tr cursor-pointer"
          :style="hoveredRowId === item.id ? { backgroundColor: highlightColor } : {}" @click="openDetail(item)"
          @mouseenter="onRowEnter(item, $event)" @mouseleave="onRowLeave">
          <td v-for="col in columns" :key="col.key" :class="col.align ? `text-${col.align}` : ''"
            class="v-data-table__td">
            <template v-if="col.key === 'date'">{{ formatDate(item.date) }}</template>
            <template v-else-if="col.key === 'flag'">{{ formatDateTime(item.flag) }}</template>
            <template v-else-if="col.key === 'total_net'">{{ formatCurrency(item.total_net) }}</template>
            <template v-else-if="col.key === 'total_gross'">{{ formatCurrency(item.total_gross) }}</template>
            <template v-else-if="col.key === 'actions'">
              <v-icon size="small" @click.stop="openDetail(item)">mdi-pencil</v-icon>
              <v-icon size="small" class="ml-1" color="error" @click.stop="deleteMovement(item)">mdi-delete</v-icon>
            </template>
            <template v-else>{{ item[col.key] }}</template>
          </td>
        </tr>
      </template>
    </v-data-table>

    <Teleport to="body">
      <div v-if="detailOverlay && hoveredItem" :style="overlayStyle">
        <v-card min-width="400" max-width="600" :style="{
          pointerEvents: 'auto',
          backgroundColor: highlightColor,
          borderLeft: `2px solid ${primaryColor}`,
          borderRight: `2px solid ${primaryColor}`,
          borderTop: overlayAbove ? `2px solid ${primaryColor}` : 'none',
          borderBottom: overlayAbove ? 'none' : `2px solid ${primaryColor}`,
          borderTopLeftRadius: overlayAbove ? undefined : 0,
          borderTopRightRadius: overlayAbove ? undefined : 0,
          borderBottomLeftRadius: overlayAbove ? 0 : undefined,
          borderBottomRightRadius: overlayAbove ? 0 : undefined,
          boxShadow: '0 4px 16px rgba(0,0,0,0.5)',
        }" @mouseenter="onOverlayEnter" @mouseleave="onOverlayLeave">
          <v-card-text class="pa-0">
            <template v-if="detailsLoading[hoveredItem.id]">
              <div class="pa-4 text-center"><v-progress-circular indeterminate size="24" /></div>
            </template>
            <template v-else-if="detailsCache[hoveredItem.id]?.length">
              <v-table density="compact">
                <thead>
                  <tr>
                    <th class="text-subtitle-2" :style="{ backgroundColor: highlightColor }">Artikel</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">Menge</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">EP</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">Netto</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">Brutto</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="d in detailsCache[hoveredItem.id]" :key="d.id">
                    <td>{{ d.article_name }}</td>
                    <td class="text-end">{{ Number(d.quantity).toFixed(2) }}</td>
                    <td class="text-end">{{ formatCurrency(d.unit_price) }}</td>
                    <td class="text-end">{{ formatCurrency(d.line_net) }}</td>
                    <td class="text-end">{{ formatCurrency(d.line_gross) }}</td>
                  </tr>
                </tbody>
              </v-table>
            </template>
            <template v-else>
              <div class="pa-4 text-medium-emphasis text-caption">Keine Positionen</div>
            </template>
          </v-card-text>
        </v-card>
      </div>
    </Teleport>

    <v-dialog v-model="dialog" max-width="1100" persistent>
      <StockMovementDialog ref="movementDialog" :movement="selectedMovement" :movement-type="movementType"
        @saved="onSaved" @refresh="fetchMovements" @close="dialog = false" />
    </v-dialog>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useHotkey, useTheme } from 'vuetify'
import { usePeriodStore } from '../stores/period'
import { useCsvExport } from '../composables/useCsvExport'
import { hexToRgba } from '../utils/color'
import api from '../api'
import StockMovementDialog from '../components/StockMovementDialog.vue'

const periodStore = usePeriodStore()
const { exportCsv } = useCsvExport()
const theme = useTheme()

const primaryColor = computed(() => theme.current.value.colors.primary)
const highlightColor = computed(() => hexToRgba(primaryColor.value, 0.12))

const movements = ref([])
const loading = ref(false)
const movementType = ref('delivery')
const dialog = ref(false)
const movementDialog = ref(null)
const selectedMovement = ref(null)
const detailsCache = ref({})
const detailsLoading = ref({})
const detailOverlay = ref(false)
const hoveredItem = ref(null)
const hoveredRowId = ref(null)
let hideTimer = null
const rowBottom = ref(0)
const rowTop = ref(0)
const filterPartner = ref(null)
const filterArticles = ref([])
const filterComment = ref('')
const filterFlagDate = ref(null)
const filterFlagMode = ref('before')
const warehouseArticles = ref([])

const overlayAbove = computed(() => rowBottom.value > window.innerHeight / 2)

const overlayStyle = computed(() => {
  const base = { position: 'fixed', left: 0, right: 0, zIndex: 2000, display: 'flex', justifyContent: 'center', pointerEvents: 'none' }
  if (overlayAbove.value) {
    return { ...base, bottom: (window.innerHeight - rowTop.value) + 'px' }
  }
  return { ...base, top: rowBottom.value + 'px' }
})

const partnerOptions = computed(() => {
  const names = [...new Set(movements.value.map(m => m.partner_name).filter(Boolean))]
  return names.sort()
})

const filteredMovements = computed(() => {
  let list = movements.value
  if (filterPartner.value) {
    list = list.filter(m => m.partner_name === filterPartner.value)
  }
  if (filterComment.value) {
    const q = filterComment.value.toLowerCase()
    list = list.filter(m => m.comment?.toLowerCase().includes(q))
  }
  if (filterFlagMode.value === 'none') {
    // "Ohne" shows only unflagged movements; the date is ignored
    list = list.filter(m => !m.flag)
  } else if (filterFlagDate.value) {
    // Compare local calendar days (YYYY-MM-DD); the selected day itself is included either way
    const selected = filterFlagDate.value
    list = list.filter(m => {
      if (!m.flag) return false
      const flagDay = toLocalIsoDate(m.flag)
      return filterFlagMode.value === 'before' ? flagDay <= selected : flagDay >= selected
    })
  }
  return list
})

const headers = [
  { title: 'Datum', key: 'date' },
  { title: 'Partner', key: 'partner_name' },
  { title: 'Kommentar', key: 'comment' },
  { title: 'Flag', key: 'flag' },
  { title: 'Netto', key: 'total_net', align: 'end' },
  { title: 'Brutto', key: 'total_gross', align: 'end' },
  { title: '', key: 'actions', sortable: false, align: 'end' },
]

async function fetchMovements() {
  if (!periodStore.currentPeriodId) return
  loading.value = true
  detailsCache.value = {}
  detailsLoading.value = {}
  try {
    const params = new URLSearchParams({
      period_id: periodStore.currentPeriodId,
      movement_type: movementType.value,
    })
    filterArticles.value.forEach(id => params.append('article_id', id))
    const res = await api.get(`/stock-movements/?${params}`)
    movements.value = res.data.results || res.data
  } finally {
    loading.value = false
  }
}

async function fetchWarehouseArticles() {
  if (!periodStore.currentPeriodId) return
  const res = await api.get('/warehouse-articles/', {
    params: { period_id: periodStore.currentPeriodId },
  })
  warehouseArticles.value = res.data.results || res.data
}

function onRowEnter(item, event) {
  clearTimeout(hideTimer)
  hoveredRowId.value = item.id
  const rect = event.currentTarget.getBoundingClientRect()
  rowBottom.value = rect.bottom
  rowTop.value = rect.top
  hoveredItem.value = item
  detailOverlay.value = true
  loadDetails(item.id)
}

function onRowLeave() {
  hideTimer = setTimeout(() => {
    detailOverlay.value = false
    hoveredRowId.value = null
  }, 150)
}

function onOverlayEnter() {
  clearTimeout(hideTimer)
}

function onOverlayLeave() {
  detailOverlay.value = false
  hoveredRowId.value = null
}

async function loadDetails(id) {
  if (detailsCache.value[id] !== undefined) return
  detailsLoading.value[id] = true
  try {
    const res = await api.get(`/stock-movements/${id}/details/`)
    detailsCache.value[id] = res.data.results || res.data
  } catch {
    detailsCache.value[id] = []
  } finally {
    detailsLoading.value[id] = false
  }
}

function openNew() {
  selectedMovement.value = null
  dialog.value = true
}

function openDetail(item) {
  selectedMovement.value = item
  dialog.value = true
}

async function deleteMovement(item) {
  if (!confirm(`Lagerbewegung #${item.id} wirklich löschen?`)) return
  await api.delete(`/stock-movements/${item.id}/`)
  await fetchMovements()
}

function onSaved() {
  dialog.value = false
  fetchMovements()
}

function exportCsvAction() {
  exportCsv(
    ['date', 'partner_name', 'comment', 'total_gross'],
    movements.value,
    'lagerbewegungen.csv'
  )
}

function formatDate(dt) {
  return dt ? new Date(dt).toLocaleDateString('de-AT') : ''
}

function formatDateTime(dt) {
  return dt ? new Date(dt).toLocaleString('de-AT') : ''
}

function toLocalIsoDate(dt) {
  const d = new Date(dt)
  const pad = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function formatCurrency(val) {
  return val != null ? Number(val).toFixed(2) + '\u00a0€' : ''
}

useHotkey('alt+n', () => {
  if (dialog.value) movementDialog.value?.hotkeyAddLine()
  else openNew()
}, { inputs: true })

useHotkey('alt+d', () => {
  if (dialog.value) movementDialog.value?.hotkeyRemoveLine()
}, { inputs: true })

useHotkey('alt+s', () => {
  if (dialog.value) movementDialog.value?.hotkeySave()
}, { inputs: true })

useHotkey('alt+c', () => {
  if (dialog.value) movementDialog.value?.hotkeyClose()
}, { inputs: true })

watch(() => periodStore.currentPeriodId, () => {
  filterPartner.value = null
  filterArticles.value = []
  filterComment.value = ''
  filterFlagDate.value = null
  filterFlagMode.value = 'before'
  fetchMovements()
  fetchWarehouseArticles()
})
watch(movementType, () => {
  filterPartner.value = null
  filterArticles.value = []
  filterComment.value = ''
  filterFlagDate.value = null
  filterFlagMode.value = 'before'
  fetchMovements()
})
watch(filterArticles, fetchMovements)
onMounted(() => {
  fetchMovements()
  fetchWarehouseArticles()
})
</script>
