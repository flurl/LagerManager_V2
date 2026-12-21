<template>
  <div>
    <v-row class="mb-2" align="center">
      <v-col><h2>Angebote</h2></v-col>
      <v-col cols="auto">
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openNew">Neues Angebot</v-btn>
      </v-col>
    </v-row>

    <v-row dense class="mb-2" align="center">
      <v-col cols="12" sm="4">
        <v-text-field v-model="filterText" label="Suche (Nr., Adresse)" prepend-inner-icon="mdi-magnify"
          clearable density="compact" hide-details />
      </v-col>
      <v-col cols="12" sm="2">
        <v-text-field v-model="filterFrom" label="Datum von" type="date" clearable density="compact" hide-details />
      </v-col>
      <v-col cols="12" sm="2">
        <v-text-field v-model="filterTo" label="Datum bis" type="date" clearable density="compact" hide-details />
      </v-col>
      <v-col cols="12" sm="4">
        <v-select v-model="filterStatus" :items="statusOptions" label="Status" multiple chips closable-chips
          clearable density="compact" hide-details />
      </v-col>
    </v-row>

    <v-data-table :headers="headers" :items="filteredItems" :loading="loading" density="compact">
      <template #item="{ item, columns }">
        <tr class="v-data-table__tr cursor-pointer"
          :style="hoveredRowId === item.id ? { backgroundColor: highlightColor } : {}"
          @click="item.status === 'draft' ? openEdit(item) : openPreview(item)"
          @mouseenter="onRowEnter(item, $event)" @mouseleave="onRowLeave">
          <td v-for="col in columns" :key="col.key" :class="col.align ? `text-${col.align}` : ''"
            class="v-data-table__td">
            <template v-if="col.key === 'status'">
              <v-chip size="x-small" :color="statusColor(item.status)">{{ statusLabel(item.status) }}</v-chip>
            </template>
            <!-- Plain text like the other cells (a click opens the document); only
                 the icon links to the customer / address. -->
            <template v-else-if="col.key === 'customer_display'">
              {{ item.customer_display }}
              <v-tooltip v-if="item.customer" text="Kunde öffnen"><template #activator="{ props }">
                <router-link v-bind="props" :to="{ path: '/customers', query: { openId: item.customer } }"
                  class="text-decoration-none" @click.stop>
                  <v-icon size="x-small" color="primary" class="ml-1">mdi-account-arrow-right</v-icon>
                </router-link>
              </template></v-tooltip>
            </template>
            <template v-else-if="col.key === 'address_display'">
              {{ item.address_display }}
              <v-tooltip v-if="item.address" text="Adresse öffnen"><template #activator="{ props }">
                <router-link v-bind="props" :to="{ path: '/addresses', query: { openId: item.address } }"
                  class="text-decoration-none" @click.stop>
                  <v-icon size="x-small" color="primary" class="ml-1">mdi-map-marker-right</v-icon>
                </router-link>
              </template></v-tooltip>
            </template>
            <template v-else-if="col.key === 'gross_total'">{{ Number(item.gross_total).toFixed(2) }} €</template>
            <template v-else-if="col.key === 'actions'">
              <v-tooltip text="Vorschau"><template #activator="{ props }">
                <v-icon v-bind="props" size="small" @click.stop="openPreview(item)">mdi-eye-outline</v-icon>
              </template></v-tooltip>
              <v-tooltip v-if="item.status === 'draft'" text="Ausstellen"><template #activator="{ props }">
                <v-icon v-bind="props" size="small" class="ml-1" @click.stop="issueOffer(item)">mdi-file-check</v-icon>
              </template></v-tooltip>
              <v-tooltip v-if="['draft','issued','sent'].includes(item.status)" text="Per E-Mail versenden"><template #activator="{ props }">
                <v-icon v-bind="props" size="small" class="ml-1" @click.stop="openSend(item)">mdi-send</v-icon>
              </template></v-tooltip>
              <v-tooltip :text="item.attachment_count ? `Anhänge (${item.attachment_count})` : 'Anhänge'">
                <template #activator="{ props }">
                  <v-icon v-bind="props" size="small" class="ml-1"
                    :color="item.attachment_count ? 'primary' : undefined"
                    @click.stop="openAttachments(item)">mdi-paperclip</v-icon>
                </template>
              </v-tooltip>
              <v-tooltip v-if="['issued','sent','accepted'].includes(item.status)" text="In Rechnung umwandeln">
                <template #activator="{ props }">
                  <v-icon v-bind="props" size="small" class="ml-1" color="success" @click.stop="convertToInvoice(item)">mdi-file-send</v-icon>
                </template>
              </v-tooltip>
              <v-tooltip v-if="item.status !== 'draft'" text="Kopieren"><template #activator="{ props }">
                <v-icon v-bind="props" size="small" class="ml-1" @click.stop="duplicateItem(item)">mdi-content-copy</v-icon>
              </template></v-tooltip>
              <v-icon v-if="item.status === 'draft'" size="small" class="ml-1" @click.stop="openEdit(item)">mdi-pencil</v-icon>
              <v-icon v-if="item.status === 'draft'" size="small" class="ml-1" color="error" @click.stop="deleteItem(item)">mdi-delete</v-icon>
              <v-tooltip text="Verlauf"><template #activator="{ props }">
                <v-icon v-bind="props" size="small" class="ml-1" @click.stop="openHistory(item)">mdi-history</v-icon>
              </template></v-tooltip>
            </template>
            <template v-else>{{ item[col.key] }}</template>
          </td>
        </tr>
      </template>
    </v-data-table>

    <Teleport to="body">
      <div v-if="detailOverlay && hoveredItem" :style="overlayStyle">
        <v-card min-width="400" max-width="700" :style="{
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
            <template v-if="linesLoading[hoveredItem.id]">
              <div class="pa-4 text-center"><v-progress-circular indeterminate size="24" /></div>
            </template>
            <template v-else-if="linesCache[hoveredItem.id]?.length">
              <v-table density="compact">
                <thead>
                  <tr>
                    <th class="text-subtitle-2" :style="{ backgroundColor: highlightColor }">Bezeichnung</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">Menge</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">EP</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">Netto</th>
                    <th class="text-end text-subtitle-2" :style="{ backgroundColor: highlightColor }">Brutto</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="line in linesCache[hoveredItem.id]" :key="line.id">
                    <td>{{ line.description || line.billing_article_name }}</td>
                    <td class="text-end">{{ Number(line.quantity).toFixed(2) }} {{ line.unit }}</td>
                    <td class="text-end">{{ formatCurrency(line.unit_price) }}</td>
                    <td class="text-end">{{ formatCurrency(line.net_amount) }}</td>
                    <td class="text-end">{{ formatCurrency(line.gross_amount) }}</td>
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

    <!-- Edit / New dialog -->
    <v-dialog v-model="dialog" max-width="1400" persistent>
      <OfferDialog :offer="selectedOffer" @saved="onSaved" @close="dialog = false" />
    </v-dialog>

    <!-- Preview dialog -->
    <!-- The document as it always goes out: with its mandatory attachments
         (Berichtigungsnoten) merged in.  Download saves this same PDF. -->
    <PdfPreviewDialog
      v-model="previewDialog"
      :api-path="previewPath ? mergedDocumentPath(previewPath) : null"
      :title="previewTitle"
    />

    <HistoryDialog v-if="historyItem" v-model="historyDialog" :api-path="`/offers/${historyItem.id}`" />

    <DocumentAttachmentsDialog
      v-if="attachmentsItem"
      v-model="attachmentsDialog"
      :doc-status="attachmentsItem.status"
      :api-path="`/offers/${attachmentsItem.id}`"
      :doc-label="`Angebot ${attachmentsItem.number || '#' + attachmentsItem.id}`"
      @changed="fetchItems"
    />

    <SendEmailDialog
      v-if="sendItem"
      v-model="sendDialog"
      :api-path="`/offers/${sendItem.id}`"
      :doc-label="`Angebot ${sendItem.number || '#' + sendItem.id}`"
      @sent="onSent"
    />
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useTheme } from 'vuetify'
import { hexToRgba } from '../utils/color'
import api from '../api'
import OfferDialog from '../components/OfferDialog.vue'
import PdfPreviewDialog from '../components/PdfPreviewDialog.vue'
import { mergedDocumentPath } from '../utils/attachmentPreview'
import HistoryDialog from '../components/HistoryDialog.vue'
import SendEmailDialog from '../components/SendEmailDialog.vue'
import DocumentAttachmentsDialog from '../components/DocumentAttachmentsDialog.vue'

const router = useRouter()
const theme = useTheme()
const primaryColor = computed(() => theme.current.value.colors.primary)
const highlightColor = computed(() => hexToRgba(primaryColor.value, 0.12))

const items = ref([])
const filterText = ref('')
const filterFrom = ref('')
const filterTo = ref('')
const filterStatus = ref([])
const loading = ref(false)

const filteredItems = computed(() => {
  return items.value.filter(item => {
    if (filterText.value) {
      const q = filterText.value.toLowerCase()
      if (!(item.number || '').toLowerCase().includes(q) && !(item.address_display || '').toLowerCase().includes(q)) return false
    }
    if (filterFrom.value && item.document_date < filterFrom.value) return false
    if (filterTo.value && item.document_date > filterTo.value) return false
    if (filterStatus.value?.length && !filterStatus.value.includes(item.status)) return false
    return true
  })
})
const dialog = ref(false)
const selectedOffer = ref(null)
const previewDialog = ref(false)
const previewPath = ref(null)
const previewTitle = ref('')
const historyDialog = ref(false)
const historyItem = ref(null)
const sendDialog = ref(false)
const sendItem = ref(null)
const attachmentsDialog = ref(false)
const attachmentsItem = ref(null)

const linesCache = ref({})
const linesLoading = ref({})
const detailOverlay = ref(false)
const hoveredItem = ref(null)
const hoveredRowId = ref(null)
let hideTimer = null
const rowBottom = ref(0)
const rowTop = ref(0)

const overlayAbove = computed(() => rowBottom.value > window.innerHeight / 2)

const overlayStyle = computed(() => {
  const base = { position: 'fixed', left: 0, right: 0, zIndex: 2000, display: 'flex', justifyContent: 'center', pointerEvents: 'none' }
  if (overlayAbove.value) {
    return { ...base, bottom: (window.innerHeight - rowTop.value) + 'px' }
  }
  return { ...base, top: rowBottom.value + 'px' }
})

const headers = [
  { title: 'Nr.', key: 'number' },
  { title: 'Kunde', key: 'customer_display' },
  { title: 'Adresse', key: 'address_display' },
  { title: 'Datum', key: 'document_date' },
  { title: 'Gültig bis', key: 'valid_until' },
  { title: 'Status', key: 'status' },
  { title: 'Brutto', key: 'gross_total', align: 'end' },
  { title: '', key: 'actions', sortable: false, align: 'end' },
]

const STATUS_LABELS = {
  draft: 'Entwurf', issued: 'Ausgestellt', sent: 'Versendet',
  accepted: 'Angenommen', rejected: 'Abgelehnt', converted: 'Umgewandelt',
}
const STATUS_COLORS = {
  draft: 'grey', issued: 'info', sent: 'primary',
  accepted: 'success', rejected: 'error', converted: 'purple',
}
const statusOptions = Object.entries(STATUS_LABELS).map(([value, title]) => ({ value, title }))
function statusLabel(s) { return STATUS_LABELS[s] || s }
function statusColor(s) { return STATUS_COLORS[s] || 'grey' }

async function fetchItems() {
  loading.value = true
  linesCache.value = {}
  linesLoading.value = {}
  try {
    const res = await api.get('/offers/')
    items.value = res.data.results || res.data
  } finally {
    loading.value = false
  }
}

function openNew() { selectedOffer.value = null; dialog.value = true }
function openEdit(item) { selectedOffer.value = item; dialog.value = true }

async function onSaved() {
  dialog.value = false
  await fetchItems()
}

async function issueOffer(item) {
  if (!confirm(`Angebot ausstellen? Dabei wird eine Nummer vergeben.`)) return
  await api.post(`/offers/${item.id}/issue/`)
  await fetchItems()
}

async function convertToInvoice(item) {
  if (!confirm(`Angebot ${item.number || '#' + item.id} in eine Rechnung umwandeln?`)) return
  const res = await api.post(`/offers/${item.id}/convert/`)
  router.push({ path: '/invoices', query: { openId: res.data.id } })
}

function openPreview(item) {
  previewPath.value = `/offers/${item.id}`
  previewTitle.value = `Angebot ${item.number || '#' + item.id}`
  previewDialog.value = true
}

function openHistory(item) {
  historyItem.value = item
  historyDialog.value = true
}

function openAttachments(item) {
  attachmentsItem.value = item
  attachmentsDialog.value = true
}

function openSend(item) {
  sendItem.value = item
  sendDialog.value = true
}

async function onSent() {
  await fetchItems()
}

async function duplicateItem(item) {
  const res = await api.post(`/offers/${item.id}/duplicate/`)
  await fetchItems()
  openEdit(res.data)
}

async function deleteItem(item) {
  if (!confirm(`Angebot ${item.number || '#' + item.id} wirklich löschen?`)) return
  await api.delete(`/offers/${item.id}/`)
  await fetchItems()
}

function onRowEnter(item, event) {
  clearTimeout(hideTimer)
  hoveredRowId.value = item.id
  const rect = event.currentTarget.getBoundingClientRect()
  rowBottom.value = rect.bottom
  rowTop.value = rect.top
  hoveredItem.value = item
  detailOverlay.value = true
  loadLines(item.id)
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

async function loadLines(id) {
  if (linesCache.value[id] !== undefined) return
  linesLoading.value[id] = true
  try {
    const res = await api.get(`/offers/${id}/lines/`)
    linesCache.value[id] = res.data.results || res.data
  } catch {
    linesCache.value[id] = []
  } finally {
    linesLoading.value[id] = false
  }
}

function formatCurrency(val) {
  return val != null ? Number(val).toFixed(2) + ' €' : ''
}

onMounted(fetchItems)
</script>
