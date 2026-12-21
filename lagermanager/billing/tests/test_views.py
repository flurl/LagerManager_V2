"""API view tests for the billing app."""
import datetime
from decimal import Decimal
from unittest.mock import patch

from auditlog.models import LogEntry
from core.models import Address
from core.services.customers import ensure_customer_for_address
from deliveries.models import TaxRate
from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from billing.models import (
    BillingArticle,
    CustomerLedgerEntry,
    Invoice,
    InvoiceLine,
    InvoiceTemplate,
    InvoiceTemplateLine,
    Offer,
    OfferLine,
    Reminder,
)


def _create_user() -> User:
    return User.objects.create_superuser('test', 'test@example.com', 'password')


def _make_tax() -> TaxRate:
    return TaxRate.objects.create(name='Normal', percent=Decimal('20.00'))


def _make_address(**kwargs: object) -> Address:
    defaults: dict[str, object] = {'vorname': 'Max', 'nachname': 'Mustermann', 'ort': 'Wien'}
    defaults.update(kwargs)
    address = Address.objects.create(**defaults)
    # Mirrors the API and the WZ sync: every address has a customer.
    ensure_customer_for_address(address)
    return address


def _make_offer(address: Address, status: str = 'draft') -> Offer:
    return Offer.objects.create(
        customer=address.customer,
        address=address,
        document_date=datetime.date(2026, 6, 15),
        status=status,
    )


def _future_due_date() -> str:
    """issue() stamps document_date with today, so due dates must not be in the past."""
    return (datetime.date.today() + datetime.timedelta(days=14)).isoformat()


def _add_line(
    invoice: Invoice, tax: TaxRate, *, quantity: str = '1', unit_price: str = '100.00',
) -> InvoiceLine:
    return InvoiceLine.objects.create(
        invoice=invoice,
        position=1,
        description='Position',
        quantity=Decimal(quantity),
        unit_price=Decimal(unit_price),
        tax_rate=tax,
    )


def _make_invoice(address: Address, status: str = 'draft') -> Invoice:
    return Invoice.objects.create(
        customer=address.customer,
        address=address,
        document_date=datetime.date(2026, 6, 15),
        due_date=datetime.date(2026, 6, 29),
        status=status,
    )


# ---------------------------------------------------------------------------
# BillingArticle
# ---------------------------------------------------------------------------

class BillingArticleViewSetTests(APITestCase):
    def setUp(self) -> None:
        self.user = _create_user()
        self.client.force_authenticate(user=self.user)
        self.tax = _make_tax()

    def test_create_and_list(self) -> None:
        resp = self.client.post('/api/billing-articles/', {
            'name': 'Beratungsleistung', 'unit_price': '150.00',
            'tax_rate': self.tax.pk, 'unit': 'Stunde',
        })
        self.assertEqual(resp.status_code, 201)
        resp_list = self.client.get('/api/billing-articles/')
        self.assertEqual(len(resp_list.json()['results']), 1)

    def test_auto_number_assigned_when_blank(self) -> None:
        resp = self.client.post('/api/billing-articles/', {
            'name': 'AutoArtikel', 'unit_price': '10.00',
        })
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['article_number'], '#0001')

    def test_auto_numbers_sequential(self) -> None:
        r1 = self.client.post('/api/billing-articles/', {'name': 'A', 'unit_price': '1.00'})
        r2 = self.client.post('/api/billing-articles/', {'name': 'B', 'unit_price': '2.00'})
        self.assertEqual(r1.json()['article_number'], '#0001')
        self.assertEqual(r2.json()['article_number'], '#0002')

    def test_manual_number_preserved(self) -> None:
        resp = self.client.post('/api/billing-articles/', {
            'name': 'ManuellerArtikel', 'unit_price': '50.00', 'article_number': 'ART-42',
        })
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['article_number'], 'ART-42')

    def test_manual_number_hash_prefix_rejected(self) -> None:
        resp = self.client.post('/api/billing-articles/', {
            'name': 'HashArtikel', 'unit_price': '5.00', 'article_number': '#manual',
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('article_number', resp.json())

    def test_active_filter(self) -> None:
        BillingArticle.objects.create(name='Aktiv', unit_price=Decimal('10'), is_active=True)
        BillingArticle.objects.create(name='Inaktiv', unit_price=Decimal('5'), is_active=False)
        resp = self.client.get('/api/billing-articles/?active=true')
        self.assertEqual(len(resp.json()['results']), 1)
        self.assertEqual(resp.json()['results'][0]['name'], 'Aktiv')


# ---------------------------------------------------------------------------
# Offer + lines + actions
# ---------------------------------------------------------------------------

class OfferViewSetTests(APITestCase):
    def setUp(self) -> None:
        self.user = _create_user()
        self.client.force_authenticate(user=self.user)
        self.tax = _make_tax()
        self.address = _make_address()

    def test_create_offer(self) -> None:
        resp = self.client.post('/api/offers/', {
            'customer': self.address.customer_id,
            'address': self.address.pk,
            'document_date': '2026-06-15',
        })
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['status'], 'draft')
        self.assertIsNone(resp.json()['number'])

    def test_valid_until_before_document_date_rejected(self) -> None:
        resp = self.client.post('/api/offers/', {
            'customer': self.address.customer_id,
            'address': self.address.pk,
            'document_date': '2026-06-15',
            'valid_until': '2026-06-10',
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('valid_until', resp.json())

    def test_valid_until_same_as_document_date_ok(self) -> None:
        resp = self.client.post('/api/offers/', {
            'customer': self.address.customer_id,
            'address': self.address.pk,
            'document_date': '2026-06-15',
            'valid_until': '2026-06-15',
        })
        self.assertEqual(resp.status_code, 201)

    def test_lines_replace(self) -> None:
        offer = _make_offer(self.address)
        lines_data = [
            {
                'offer': offer.pk, 'position': 1, 'description': 'Pos 1',
                'quantity': '2.0000', 'unit_price': '50.00', 'tax_rate': self.tax.pk,
            },
        ]
        resp = self.client.post(f'/api/offers/{offer.pk}/lines/', lines_data, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()), 1)

        # Replace with two lines
        lines_data2 = [
            {'offer': offer.pk, 'position': 1, 'description': 'A', 'quantity': '1', 'unit_price': '10.00', 'tax_rate': self.tax.pk},
            {'offer': offer.pk, 'position': 2, 'description': 'B', 'quantity': '1', 'unit_price': '20.00', 'tax_rate': self.tax.pk},
        ]
        resp2 = self.client.post(f'/api/offers/{offer.pk}/lines/', lines_data2, format='json')
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(len(resp2.json()), 2)
        self.assertEqual(OfferLine.objects.filter(offer=offer).count(), 2)

    @patch('billing.views.allocate_number', return_value='AN260601')
    def test_issue_assigns_number(self, mock_alloc: object) -> None:
        offer = _make_offer(self.address)
        resp = self.client.post(f'/api/offers/{offer.pk}/issue/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['number'], 'AN260601')
        self.assertEqual(resp.json()['status'], 'issued')

    def test_issue_non_draft_fails(self) -> None:
        offer = _make_offer(self.address, status='sent')
        resp = self.client.post(f'/api/offers/{offer.pk}/issue/')
        self.assertEqual(resp.status_code, 400)

    def test_convert_creates_invoice(self) -> None:
        offer = _make_offer(self.address, status='issued')
        OfferLine.objects.create(
            offer=offer, position=1, description='Test',
            quantity=Decimal('1'), unit_price=Decimal('100'), tax_rate=self.tax,
        )
        resp = self.client.post(f'/api/offers/{offer.pk}/convert/')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['status'], 'draft')
        # Invoice lines copied
        invoice_pk = resp.json()['id']
        inv_lines = self.client.get(f'/api/invoices/{invoice_pk}/lines/')
        self.assertEqual(len(inv_lines.json()), 1)
        self.assertEqual(inv_lines.json()[0]['description'], 'Test')
        # Offer status changed
        offer.refresh_from_db()
        self.assertEqual(offer.status, 'converted')

    def test_convert_draft_fails(self) -> None:
        offer = _make_offer(self.address)
        resp = self.client.post(f'/api/offers/{offer.pk}/convert/')
        self.assertEqual(resp.status_code, 400)

    def test_preview_returns_html(self) -> None:
        offer = _make_offer(self.address)
        resp = self.client.get(f'/api/offers/{offer.pk}/preview/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/html', resp['Content-Type'])


# ---------------------------------------------------------------------------
# Invoice + actions
# ---------------------------------------------------------------------------

class InvoiceViewSetTests(APITestCase):
    def setUp(self) -> None:
        self.user = _create_user()
        self.client.force_authenticate(user=self.user)
        self.tax = _make_tax()
        self.address = _make_address()

    def test_create_invoice(self) -> None:
        resp = self.client.post('/api/invoices/', {
            'customer': self.address.customer_id,
            'address': self.address.pk,
            'service_date': '2026-06-15',
        })
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['status'], 'draft')
        self.assertEqual(resp.json()['service_date'], '2026-06-15')

    def test_document_date_and_due_date_not_user_settable_on_create(self) -> None:
        """document_date/due_date are read-only; explicit input is ignored in favour
        of the model default (today) — they are only set for real at issue time."""
        resp = self.client.post('/api/invoices/', {
            'customer': self.address.customer_id,
            'address': self.address.pk,
            'document_date': '2026-06-15',
            'due_date': '2026-06-10',
        })
        self.assertEqual(resp.status_code, 201)
        today = datetime.date.today().isoformat()
        self.assertEqual(resp.json()['document_date'], today)
        self.assertEqual(resp.json()['due_date'], today)

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_issue_invoice_sets_document_date_to_today(self, mock_alloc: object) -> None:
        invoice = _make_invoice(self.address)
        resp = self.client.post(f'/api/invoices/{invoice.pk}/issue/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['number'], 'RE260601')
        self.assertEqual(data['status'], 'issued')
        today = datetime.date.today()
        self.assertEqual(data['document_date'], today.isoformat())
        self.assertEqual(data['due_date'], (today + datetime.timedelta(days=14)).isoformat())

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_issue_invoice_with_explicit_due_date(self, mock_alloc: object) -> None:
        invoice = _make_invoice(self.address)
        today = datetime.date.today()
        chosen_due_date = today + datetime.timedelta(days=30)
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/issue/', {'due_date': chosen_due_date.isoformat()},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['due_date'], chosen_due_date.isoformat())

    def test_issue_invoice_with_due_date_before_today_rejected(self) -> None:
        invoice = _make_invoice(self.address)
        yesterday = datetime.date.today() - datetime.timedelta(days=1)
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/issue/', {'due_date': yesterday.isoformat()},
        )
        self.assertEqual(resp.status_code, 400)

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_mark_paid(self, mock_alloc: object) -> None:
        """The shortcut books one payment for the open amount, dated as requested."""
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='issued')
        invoice.number = 'RE260601'
        invoice.save()
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        resp = self.client.post(f'/api/invoices/{invoice.pk}/mark-paid/', {'paid_at': '2026-07-01'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'paid')
        self.assertEqual(resp.json()['paid_at'], '2026-07-01')
        # The shortcut books a real payment for the whole open amount.
        payment = CustomerLedgerEntry.objects.get(
            invoice=invoice, entry_type=CustomerLedgerEntry.EntryType.PAYMENT)
        self.assertEqual(payment.amount, Decimal('-120.00'))
        self.assertEqual(payment.entry_date, datetime.date(2026, 7, 1))

    def test_mark_paid_without_open_amount_rejected(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        resp = self.client.post(f'/api/invoices/{invoice.pk}/mark-paid/', {'paid_at': '2026-07-01'})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('offenen Betrag', resp.json()['detail'])

    def test_mark_paid_twice_rejected(self) -> None:
        """Once settled there is no open amount left to mark as paid."""
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        self.client.post(f'/api/invoices/{invoice.pk}/mark-paid/', {'paid_at': '2026-07-01'})
        resp = self.client.post(f'/api/invoices/{invoice.pk}/mark-paid/', {'paid_at': '2026-07-02'})
        self.assertEqual(resp.status_code, 400)

    # ---- Issue offsets customer credit ---------------------------------

    def _give_credit(self, amount: str) -> None:
        """Book a prepayment, the way a standalone payment would."""
        from billing.services import ledger
        assert self.address.customer is not None
        ledger.record_payment(
            self.address.customer, datetime.date(2026, 6, 1), Decimal(amount))

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_issue_offsets_available_credit_automatically(self, mock_alloc: object) -> None:
        from billing.services import ledger
        self._give_credit('50.00')
        invoice = _make_invoice(self.address)
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')

        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/issue/', {'due_date': _future_due_date()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'partially_paid')
        self.assertEqual(resp.json()['paid_amount'], '50.00')
        self.assertEqual(resp.json()['open_amount'], '70.00')
        self.assertEqual(resp.json()['applied_credit'], '50.00')
        # The credit was already on the ledger — offsetting must not re-book it.
        self.assertEqual(
            ledger.customer_balance(self.address.customer), Decimal('70.00'))

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_issue_offsets_at_most_the_invoice_total(self, mock_alloc: object) -> None:
        from billing.services import ledger
        self._give_credit('500.00')
        invoice = _make_invoice(self.address)
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')

        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/issue/', {'due_date': _future_due_date()})
        self.assertEqual(resp.json()['status'], 'paid')
        self.assertEqual(resp.json()['applied_credit'], '120.00')
        self.assertEqual(resp.json()['open_amount'], '0.00')
        # 500 − 120 stays as credit for the next invoice.
        self.assertEqual(
            ledger.available_credit(self.address.customer), Decimal('380.00'))

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_issue_without_credit_is_unchanged(self, mock_alloc: object) -> None:
        invoice = _make_invoice(self.address)
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/issue/', {'due_date': _future_due_date()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'issued')
        self.assertEqual(resp.json()['open_amount'], '120.00')
        self.assertEqual(resp.json()['applied_credit'], '0.00')

    @patch('billing.views.allocate_number', return_value='RE260601')
    def test_issue_charges_the_customer_account(self, mock_alloc: object) -> None:
        from billing.services import ledger
        invoice = _make_invoice(self.address)
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        self.client.post(f'/api/invoices/{invoice.pk}/issue/', {'due_date': _future_due_date()})
        self.assertEqual(
            ledger.customer_balance(self.address.customer), Decimal('120.00'))

    # ---- Applying credit to an already-issued invoice -------------------

    def test_apply_credit_action(self) -> None:
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        # Credit arrives only after the invoice was issued.
        self._give_credit('50.00')

        resp = self.client.post(f'/api/invoices/{invoice.pk}/apply-credit/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['applied_credit'], '50.00')
        self.assertEqual(resp.json()['status'], 'partially_paid')
        self.assertEqual(resp.json()['open_amount'], '70.00')
        self.assertEqual(
            ledger.customer_balance(self.address.customer), Decimal('70.00'))

    def test_apply_credit_accepts_a_partial_amount(self) -> None:
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        self._give_credit('50.00')

        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/apply-credit/', {'amount': '20.00'})
        self.assertEqual(resp.json()['applied_credit'], '20.00')
        self.assertEqual(
            ledger.available_credit(self.address.customer), Decimal('30.00'))

    def test_apply_credit_above_the_available_amount_rejected(self) -> None:
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        self._give_credit('50.00')

        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/apply-credit/', {'amount': '80.00'})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('Guthaben', resp.json()['detail'])
        invoice.refresh_from_db()
        self.assertEqual(invoice.paid_amount, Decimal('0.00'))

    def test_apply_credit_without_any_credit_rejected(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        resp = self.client.post(f'/api/invoices/{invoice.pk}/apply-credit/')
        self.assertEqual(resp.status_code, 400)

    def test_apply_credit_on_a_draft_rejected(self) -> None:
        invoice = _make_invoice(self.address)
        self._give_credit('50.00')
        resp = self.client.post(f'/api/invoices/{invoice.pk}/apply-credit/')
        self.assertEqual(resp.status_code, 400)

    def test_credit_payments_cannot_be_posted_directly(self) -> None:
        """method=credit is no payment method: credit is applied, never booked as money in."""
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        resp = self.client.post('/api/payments/', {
            'customer': self.address.customer_id,
            'invoice': invoice.pk,
            'payment_date': '2026-07-01',
            'amount': '120.00',
            'method': 'credit',
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('method', resp.json())
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'issued')

    # ---- Status ripple --------------------------------------------------

    def test_cancel_allowed_on_a_partially_paid_invoice(self) -> None:
        invoice = _make_invoice(self.address, status='partially_paid')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/', {'reason': 'Test'}, format='json')
        self.assertEqual(resp.status_code, 201)

    def test_create_reminder_allowed_on_a_partially_paid_invoice(self) -> None:
        invoice = _make_invoice(self.address, status='partially_paid')
        resp = self.client.post(f'/api/invoices/{invoice.pk}/create-reminder/')
        self.assertEqual(resp.status_code, 201)

    def _make_reversal(self) -> Invoice:
        """An issued Stornorechnung for a cancelled original — open by status, yet never owed."""
        original = _make_invoice(self.address, status='cancelled')
        reversal = _make_invoice(self.address, status='issued')
        reversal.reverses = original
        reversal.save(update_fields=['reverses'])
        return reversal

    def test_create_reminder_refused_on_a_reversal(self) -> None:
        """The create-reminder action refuses a Stornorechnung (400, no reminder).

        It only cancels another invoice and is never paid itself, so there is nothing to dun.
        """
        reversal = self._make_reversal()
        resp = self.client.post(f'/api/invoices/{reversal.pk}/create-reminder/')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(Reminder.objects.filter(invoice=reversal).exists())

    def test_reminder_cannot_be_created_for_a_reversal(self) -> None:
        """POST /api/reminders/ for a Stornorechnung is rejected on the invoice field."""
        reversal = self._make_reversal()
        resp = self.client.post('/api/reminders/', {
            'invoice': reversal.pk,
            'level': 1,
            'reminder_date': '2026-07-20',
            'due_date': '2026-08-03',
            'fee': '0.00',
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('invoice', resp.json())

    def test_a_draft_reminder_for_a_reversal_cannot_be_issued(self) -> None:
        """A draft reminder for a Stornorechnung (e.g. from before this rule) cannot be issued.

        Issuing would assign a number and book a fee on something that is never owed.
        """
        reversal = self._make_reversal()
        reminder = Reminder.objects.create(
            invoice=reversal,
            level=1,
            reminder_date=datetime.date(2026, 7, 20),
            due_date=datetime.date(2026, 8, 3),
        )
        resp = self.client.post(f'/api/reminders/{reminder.pk}/issue/')
        self.assertEqual(resp.status_code, 400)
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, Reminder.Status.DRAFT)
        self.assertIsNone(reminder.number)

    def test_cancel_carries_the_customer_to_the_storno(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Test', 'create_draft': True}, format='json')
        self.assertEqual(resp.json()['reverse']['customer'], self.address.customer_id)
        self.assertEqual(resp.json()['draft']['customer'], self.address.customer_id)

    def test_cancel_turns_payments_into_credit(self) -> None:
        """Cancelling a partly paid invoice hands the paid money back as credit.

        The Storno settles the whole invoice amount, so the 50 already paid are
        released and become available for the customer's next invoice.
        """
        from billing.services import ledger
        assert self.address.customer is not None
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        ledger.record_payment(
            self.address.customer, datetime.date(2026, 7, 1), Decimal('50.00'),
            invoice=invoice)

        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/', {'reason': 'Test'}, format='json')

        self.assertEqual(resp.status_code, 201)
        self.assertEqual(ledger.available_credit(self.address.customer), Decimal('50.00'))
        self.assertEqual(ledger.customer_balance(self.address.customer), Decimal('-50.00'))

    def test_history_includes_applied_credit(self) -> None:
        """Applying credit books no payment, only an allocation — which history shows."""
        from billing.services import ledger
        assert self.address.customer is not None
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        ledger.record_payment(self.address.customer, datetime.date(2026, 6, 1), Decimal('50.00'))
        self.client.post(f'/api/invoices/{invoice.pk}/apply-credit/')

        entries = self.client.get(f'/api/invoices/{invoice.pk}/history/').json()

        self.assertIn('payment', [e['source'] for e in entries])

    def test_duplicate_carries_the_customer(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        resp = self.client.post(f'/api/invoices/{invoice.pk}/duplicate/')
        self.assertEqual(resp.json()['customer'], self.address.customer_id)

    def test_address_from_another_customer_rejected(self) -> None:
        other = _make_address(vorname='Erika', nachname='Musterfrau')
        resp = self.client.post('/api/invoices/', {
            'customer': self.address.customer_id,
            'address': other.pk,
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('address', resp.json())

    def test_invoice_without_a_customer_rejected(self) -> None:
        resp = self.client.post('/api/invoices/', {'address': self.address.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('customer', resp.json())

    # ---- Preview --------------------------------------------------------

    def test_preview_has_no_payment_block_without_payments(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        html = self.client.get(f'/api/invoices/{invoice.pk}/preview/').content.decode()
        self.assertNotIn('Bereits bezahlt', html)

    def test_history_includes_payments(self) -> None:
        """The invoice history merges in the payments booked for it."""
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='issued')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        self.client.post('/api/payments/', {
            'customer': self.address.customer_id,
            'invoice': invoice.pk,
            'payment_date': '2026-07-01',
            'amount': '50.00',
        })
        entries = self.client.get(f'/api/invoices/{invoice.pk}/history/').json()
        self.assertIn('payment', [e['source'] for e in entries])

    def test_update_draft_allowed(self) -> None:
        invoice = _make_invoice(self.address)
        resp = self.client.patch(f'/api/invoices/{invoice.pk}/', {'notes': 'Updated'})
        self.assertEqual(resp.status_code, 200)

    def test_update_non_draft_rejected(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        resp = self.client.patch(f'/api/invoices/{invoice.pk}/', {'notes': 'Updated'})
        self.assertEqual(resp.status_code, 400)

    def test_delete_draft_allowed(self) -> None:
        invoice = _make_invoice(self.address)
        resp = self.client.delete(f'/api/invoices/{invoice.pk}/')
        self.assertEqual(resp.status_code, 204)

    def test_delete_non_draft_rejected(self) -> None:
        for st in ('issued', 'sent', 'paid', 'cancelled'):
            invoice = _make_invoice(self.address, status=st)
            resp = self.client.delete(f'/api/invoices/{invoice.pk}/')
            self.assertEqual(resp.status_code, 400, msg=f'Expected 400 for status={st}')

    def test_lines_post_non_draft_rejected(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        resp = self.client.post(f'/api/invoices/{invoice.pk}/lines/', [], format='json')
        self.assertEqual(resp.status_code, 400)

    @patch('billing.views.allocate_number', return_value='RE260699')
    def test_cancel_issued_invoice(self, mock_alloc: object) -> None:
        invoice = _make_invoice(self.address, status='issued')
        invoice.number = 'RE260601'
        invoice.save()
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Falsche Adresse'},
            format='json',
        )
        self.assertEqual(resp.status_code, 201)
        # Original becomes cancelled
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'cancelled')
        # Response contains the reverse invoice
        self.assertIn('reverse', resp.json())
        self.assertEqual(resp.json()['reverse']['status'], 'issued')

    @patch('billing.views.allocate_number', return_value='RE260699')
    def test_cancel_sent_invoice(self, mock_alloc: object) -> None:
        invoice = _make_invoice(self.address, status='sent')
        invoice.number = 'RE260602'
        invoice.save()
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Storno auf Kundenwunsch'},
            format='json',
        )
        self.assertEqual(resp.status_code, 201)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'cancelled')

    def test_cancel_draft_fails(self) -> None:
        invoice = _make_invoice(self.address)
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Irrtum'},
            format='json',
        )
        self.assertEqual(resp.status_code, 400)

    def test_cancel_requires_reason(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        # No reason at all
        resp = self.client.post(f'/api/invoices/{invoice.pk}/cancel/', {}, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('Stornierungsgrund', resp.json()['detail'])
        # Empty string reason
        resp2 = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/', {'reason': '   '}, format='json',
        )
        self.assertEqual(resp2.status_code, 400)
        # Nothing was cancelled
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'issued')

    @patch('billing.views.allocate_number', return_value='RE260699')
    def test_cancel_creates_reverse_invoice(self, mock_alloc: object) -> None:
        """Reverse invoice has negated lines, issued status, and links back to original."""
        invoice = _make_invoice(self.address, status='issued')
        invoice.number = 'RE260603'
        invoice.save()
        InvoiceLine.objects.create(
            invoice=invoice, position=1, description='Beratung',
            quantity=Decimal('2.0000'), unit_price=Decimal('100.00'), tax_rate=self.tax,
        )
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Doppelt erfasst', 'create_draft': False},
            format='json',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertIsNone(data['draft'])
        reverse_data = data['reverse']
        self.assertEqual(reverse_data['status'], 'issued')
        self.assertEqual(reverse_data['reverses'], invoice.pk)
        self.assertEqual(reverse_data['number'], 'RE260699')
        self.assertIn('Stornorechnung für Rechnung RE260603', reverse_data['notes'])
        self.assertIn('Doppelt erfasst', reverse_data['notes'])
        # Line quantities are negated
        reverse_id = reverse_data['id']
        lines_resp = self.client.get(f'/api/invoices/{reverse_id}/lines/')
        lines = lines_resp.json()
        self.assertEqual(len(lines), 1)
        self.assertEqual(Decimal(lines[0]['quantity']), Decimal('-2.0000'))
        self.assertEqual(Decimal(lines[0]['unit_price']), Decimal('100.00'))
        # Totals are negative
        self.assertLess(Decimal(reverse_data['net_total']), Decimal('0'))

    @patch('billing.views.allocate_number', return_value='RE260699')
    def test_cancel_with_create_draft(self, mock_alloc: object) -> None:
        """When create_draft=True, a draft copy of the original is also returned."""
        invoice = _make_invoice(self.address, status='issued')
        invoice.number = 'RE260604'
        invoice.save()
        InvoiceLine.objects.create(
            invoice=invoice, position=1, description='Test',
            quantity=Decimal('1.0000'), unit_price=Decimal('50.00'), tax_rate=self.tax,
        )
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Korrektur erforderlich', 'create_draft': True},
            format='json',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        draft_data = data['draft']
        self.assertIsNotNone(draft_data)
        self.assertEqual(draft_data['status'], 'draft')
        self.assertIsNone(draft_data['reverses'])
        # Draft has positive lines (copy of original)
        draft_id = draft_data['id']
        lines_resp = self.client.get(f'/api/invoices/{draft_id}/lines/')
        lines = lines_resp.json()
        self.assertEqual(len(lines), 1)
        self.assertEqual(Decimal(lines[0]['quantity']), Decimal('1.0000'))

    @patch('billing.views.allocate_number', return_value='RE260699')
    def test_cancel_sets_original_cancelled(self, mock_alloc: object) -> None:
        """Original invoice status must be cancelled after the reversal."""
        invoice = _make_invoice(self.address, status='issued')
        invoice.number = 'RE260605'
        invoice.save()
        self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Storno'},
            format='json',
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.CANCELLED)

    @patch('billing.views.allocate_number', return_value='RE260699')
    def test_cancel_reversal_heading_in_preview(self, mock_alloc: object) -> None:
        """Preview HTML for a reversal invoice must contain 'Stornorechnung'."""
        invoice = _make_invoice(self.address, status='issued')
        invoice.number = 'RE260606'
        invoice.save()
        resp = self.client.post(
            f'/api/invoices/{invoice.pk}/cancel/',
            {'reason': 'Test'},
            format='json',
        )
        reverse_id = resp.json()['reverse']['id']
        preview = self.client.get(f'/api/invoices/{reverse_id}/preview/')
        self.assertEqual(preview.status_code, 200)
        self.assertIn('Stornorechnung', preview.content.decode())

    def test_mark_paid_from_sent(self) -> None:
        """A sent invoice can be marked paid like an issued one."""
        from billing.services import ledger
        invoice = _make_invoice(self.address, status='sent')
        _add_line(invoice, self.tax, quantity='1', unit_price='100.00')
        ledger.record_invoice_issued(invoice)
        resp = self.client.post(f'/api/invoices/{invoice.pk}/mark-paid/', {'paid_at': '2026-07-01'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'paid')

    def test_preview_returns_html(self) -> None:
        invoice = _make_invoice(self.address)
        resp = self.client.get(f'/api/invoices/{invoice.pk}/preview/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/html', resp['Content-Type'])


# ---------------------------------------------------------------------------
# InvoiceTemplate
# ---------------------------------------------------------------------------

class InvoiceTemplateTests(APITestCase):
    def setUp(self) -> None:
        self.user = _create_user()
        self.client.force_authenticate(user=self.user)
        self.tax = _make_tax()
        self.address = _make_address()
        self.invoice = _make_invoice(self.address)
        InvoiceLine.objects.create(
            invoice=self.invoice, position=1, description='Beratung',
            quantity=Decimal('2'), unit_price=Decimal('100.00'), tax_rate=self.tax,
        )

    def test_save_as_template(self) -> None:
        resp = self.client.post(
            f'/api/invoices/{self.invoice.pk}/save-as-template/',
            {'name': 'Standard-Beratung'},
            format='json',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data['name'], 'Standard-Beratung')
        self.assertEqual(len(data['lines']), 1)
        self.assertEqual(data['lines'][0]['description'], 'Beratung')
        self.assertEqual(data['net_total'], '200.00')

    def test_save_as_template_empty_name_rejected(self) -> None:
        resp = self.client.post(
            f'/api/invoices/{self.invoice.pk}/save-as-template/',
            {'name': '  '},
            format='json',
        )
        self.assertEqual(resp.status_code, 400)

    def test_save_as_template_duplicate_name_rejected(self) -> None:
        InvoiceTemplate.objects.create(name='Bestehend')
        resp = self.client.post(
            f'/api/invoices/{self.invoice.pk}/save-as-template/',
            {'name': 'Bestehend'},
            format='json',
        )
        self.assertEqual(resp.status_code, 400)

    def test_list_templates(self) -> None:
        InvoiceTemplate.objects.create(name='Vorlage A')
        InvoiceTemplate.objects.create(name='Vorlage B')
        resp = self.client.get('/api/invoice-templates/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()['results']), 2)

    def test_retrieve_template_with_lines(self) -> None:
        template = InvoiceTemplate.objects.create(name='Vorlage A')
        InvoiceTemplateLine.objects.create(
            template=template, position=1, description='Wartung',
            quantity=Decimal('1'), unit_price=Decimal('50.00'), tax_rate=self.tax,
        )
        resp = self.client.get(f'/api/invoice-templates/{template.pk}/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()['lines']), 1)

    def test_rename_template(self) -> None:
        template = InvoiceTemplate.objects.create(name='Alter Name')
        resp = self.client.patch(f'/api/invoice-templates/{template.pk}/', {'name': 'Neuer Name'})
        self.assertEqual(resp.status_code, 200)
        template.refresh_from_db()
        self.assertEqual(template.name, 'Neuer Name')

    def test_delete_template(self) -> None:
        template = InvoiceTemplate.objects.create(name='Zu löschen')
        resp = self.client.delete(f'/api/invoice-templates/{template.pk}/')
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(InvoiceTemplate.objects.filter(pk=template.pk).exists())

    def test_unauthenticated_rejected(self) -> None:
        self.client.force_authenticate(user=None)
        resp = self.client.get('/api/invoice-templates/')
        self.assertEqual(resp.status_code, 401)


# ---------------------------------------------------------------------------
# Reminder
# ---------------------------------------------------------------------------

class ReminderViewSetTests(APITestCase):
    def setUp(self) -> None:
        self.user = _create_user()
        self.client.force_authenticate(user=self.user)
        self.address = _make_address()
        self.invoice = _make_invoice(self.address, status='issued')
        self.invoice.number = 'RE260601'
        self.invoice.save()

    def test_create_reminder(self) -> None:
        resp = self.client.post('/api/reminders/', {
            'invoice': self.invoice.pk,
            'level': 1,
            'reminder_date': '2026-07-01',
            'due_date': '2026-07-15',
            'fee': '5.00',
        })
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['status'], 'draft')

    def test_reminder_due_date_before_reminder_date_rejected(self) -> None:
        resp = self.client.post('/api/reminders/', {
            'invoice': self.invoice.pk,
            'level': 1,
            'reminder_date': '2026-07-01',
            'due_date': '2026-06-25',
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('due_date', resp.json())

    def test_reminder_due_date_same_as_reminder_date_ok(self) -> None:
        resp = self.client.post('/api/reminders/', {
            'invoice': self.invoice.pk,
            'level': 1,
            'reminder_date': '2026-07-01',
            'due_date': '2026-07-01',
        })
        self.assertEqual(resp.status_code, 201)

    @patch('billing.views.allocate_number', return_value='MA260701')
    def test_issue_reminder(self, mock_alloc: object) -> None:
        reminder = Reminder.objects.create(
            invoice=self.invoice,
            level=1,
            reminder_date=datetime.date(2026, 7, 1),
            due_date=datetime.date(2026, 7, 15),
        )
        resp = self.client.post(f'/api/reminders/{reminder.pk}/issue/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['number'], 'MA260701')

    def test_filter_by_invoice(self) -> None:
        Reminder.objects.create(
            invoice=self.invoice, level=1,
            reminder_date=datetime.date(2026, 7, 1),
            due_date=datetime.date(2026, 7, 15),
        )
        resp = self.client.get(f'/api/reminders/?invoice_id={self.invoice.pk}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()['results']), 1)

    def test_preview_returns_html(self) -> None:
        reminder = Reminder.objects.create(
            invoice=self.invoice, level=1,
            reminder_date=datetime.date(2026, 7, 1),
            due_date=datetime.date(2026, 7, 15),
        )
        resp = self.client.get(f'/api/reminders/{reminder.pk}/preview/')
        self.assertEqual(resp.status_code, 200)


# ---------------------------------------------------------------------------
# Audit-log history endpoint
# ---------------------------------------------------------------------------

def _make_log_entry(obj: object, actor: User, action: int = LogEntry.Action.UPDATE) -> LogEntry:
    from django.contrib.contenttypes.models import ContentType
    ct = ContentType.objects.get_for_model(obj)  # type: ignore[type-var]
    return LogEntry.objects.create(
        content_type=ct,
        object_pk=str(obj.pk),  # type: ignore[union-attr]
        object_repr=str(obj),
        action=action,
        changes={'status': ['draft', 'issued']},
        actor=actor,
    )


class AuditLogHistoryTests(APITestCase):
    def setUp(self) -> None:
        self.user = _create_user()
        self.client.force_authenticate(user=self.user)
        self.address = _make_address()

    def test_offer_history_shape(self) -> None:
        """History endpoint returns a list with the expected keys."""
        offer = _make_offer(self.address)
        _make_log_entry(offer, self.user)
        resp = self.client.get(f'/api/offers/{offer.pk}/history/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIsInstance(data, list)
        self.assertGreaterEqual(len(data), 1)
        # The manually added UPDATE entry should be first (most recent)
        first = data[0]
        self.assertIn('id', first)
        self.assertIn('timestamp', first)
        self.assertIn('actor', first)
        self.assertIn('action', first)
        self.assertIn('changes', first)
        self.assertEqual(first['action'], LogEntry.Action.UPDATE)
        self.assertEqual(first['actor'], self.user.username)

    def test_invoice_history_returns_list(self) -> None:
        invoice = _make_invoice(self.address)
        _make_log_entry(invoice, self.user, LogEntry.Action.CREATE)
        resp = self.client.get(f'/api/invoices/{invoice.pk}/history/')
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.json(), list)
        self.assertGreaterEqual(len(resp.json()), 1)

    def test_reminder_history_returns_list(self) -> None:
        invoice = _make_invoice(self.address, status='issued')
        reminder = Reminder.objects.create(
            invoice=invoice, level=1,
            reminder_date=datetime.date(2026, 7, 1),
            due_date=datetime.date(2026, 7, 15),
        )
        _make_log_entry(reminder, self.user)
        resp = self.client.get(f'/api/reminders/{reminder.pk}/history/')
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.json(), list)
        self.assertGreaterEqual(len(resp.json()), 1)

    def test_address_history_returns_list(self) -> None:
        _make_log_entry(self.address, self.user)
        resp = self.client.get(f'/api/addresses/{self.address.pk}/history/')
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.json(), list)
        self.assertGreaterEqual(len(resp.json()), 1)

    def test_history_requires_auth(self) -> None:
        offer = _make_offer(self.address)
        self.client.logout()
        resp = self.client.get(f'/api/offers/{offer.pk}/history/')
        self.assertEqual(resp.status_code, 401)
