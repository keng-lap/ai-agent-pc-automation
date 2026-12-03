import { Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, catchError, exhaustMap, filter, finalize, of, switchMap, timer } from 'rxjs';
import {
  ChatApi,
  SoftwareUninstallCandidate,
  SoftwareUninstallChallenge,
  SoftwareUninstallInventory,
  SoftwareUninstallJob,
  SoftwareUninstallProposal,
  UiLanguage,
} from '../chat/chat-api';

const TERMINAL_STATES = new Set(['SUCCEEDED', 'FAILED', 'UNKNOWN']);

@Component({
  selector: 'app-software-uninstall',
  standalone: true,
  templateUrl: './software-uninstall.html',
})
export class SoftwareUninstallComponent implements OnInit {
  @Input() language: UiLanguage = 'th';

  private readonly api = inject(ChatApi);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly inventory = signal<SoftwareUninstallInventory | null>(null);
  protected readonly selectedCandidateId = signal<string | null>(null);
  protected readonly proposal = signal<SoftwareUninstallProposal | null>(null);
  protected readonly challenge = signal<SoftwareUninstallChallenge | null>(null);
  protected readonly totpCode = signal('');
  protected readonly job = signal<SoftwareUninstallJob | null>(null);
  protected readonly busy = signal(false);
  protected readonly status = signal<'loading' | 'ready' | 'unavailable'>('loading');
  protected readonly error = signal<string | null>(null);

  protected readonly selected = computed(() =>
    this.inventory()?.candidates.find((item) => item.candidate_id === this.selectedCandidateId()) ?? null,
  );

  ngOnInit(): void {
    this.refreshInventory();
    timer(0, 3000).pipe(
      filter(() => !!this.proposal() && !!this.job() && !TERMINAL_STATES.has(this.job()!.state)),
      exhaustMap(() => this.api.getSoftwareUninstallJob(this.proposal()!.plan_id).pipe(
        catchError(() => of(null)),
      )),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((job) => {
      if (job) this.job.set(job);
    });
  }

  protected refreshInventory(): void {
    this.status.set('loading');
    this.error.set(null);
    this.api.getSoftwareUninstallInventory().pipe(
      catchError(() => {
        this.status.set('unavailable');
        this.error.set(this.isThai()
          ? 'อ่านรายการโปรแกรมจาก WinGet ไม่สำเร็จ'
          : 'Could not read the installed-software inventory from WinGet.');
        return EMPTY;
      }),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((inventory) => {
      this.inventory.set(inventory);
      this.status.set('ready');
      if (!inventory.candidates.some((item) => item.candidate_id === this.selectedCandidateId())) {
        this.selectedCandidateId.set(inventory.candidates[0]?.candidate_id ?? null);
      }
    });
  }

  protected select(candidate: SoftwareUninstallCandidate): void {
    this.selectedCandidateId.set(candidate.candidate_id);
    this.proposal.set(null);
    this.challenge.set(null);
    this.job.set(null);
    this.totpCode.set('');
    this.error.set(null);
  }

  protected prepareProposal(): void {
    const candidate = this.selected();
    if (!candidate || !candidate.uninstall_capable || this.busy()) return;
    this.busy.set(true);
    this.error.set(null);
    this.api.createSoftwareUninstallProposal(candidate.candidate_id).pipe(
      catchError(() => {
        this.error.set(this.isThai()
          ? 'สร้างแผนถอนโปรแกรมไม่สำเร็จ รายการอาจเปลี่ยนแปลงแล้ว'
          : 'Could not create the uninstall proposal. The inventory may have changed.');
        return EMPTY;
      }),
      finalize(() => this.busy.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((proposal) => {
      this.proposal.set(proposal);
      this.challenge.set(null);
      this.job.set(null);
    });
  }

  protected requestChallenge(): void {
    const proposal = this.proposal();
    if (!proposal || this.busy()) return;
    this.busy.set(true);
    this.error.set(null);
    this.api.createSoftwareUninstallChallenge(proposal.plan_id).pipe(
      catchError(() => {
        this.error.set(this.isThai()
          ? 'สร้างคำขอยืนยันไม่ได้ แผนอาจหมดอายุหรือมีคำขออยู่แล้ว'
          : 'Could not create an approval challenge. The proposal may have expired or already has one.');
        return EMPTY;
      }),
      finalize(() => this.busy.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((challenge) => {
      this.challenge.set(challenge);
    });
  }

  protected confirmApproval(): void {
    const proposal = this.proposal();
    const challenge = this.challenge();
    const code = this.totpCode();
    if (!proposal || !challenge || !/^\d{6}$/.test(code) || this.busy()) return;
    this.busy.set(true);
    this.error.set(null);
    this.api.confirmSoftwareUninstall(proposal.plan_id, challenge.challenge_id, code).pipe(
      catchError(() => {
        this.error.set(this.isThai()
          ? 'ยืนยันไม่สำเร็จ รหัสอาจไม่ถูกต้องหรือคำขอหมดอายุ'
          : 'Approval failed. The code may be invalid or the challenge may have expired.');
        return EMPTY;
      }),
      finalize(() => this.busy.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe(() => {
      this.totpCode.set('');
      this.challenge.set(null);
      this.api.getSoftwareUninstallJob(proposal.plan_id).pipe(
        catchError(() => of(null)),
        takeUntilDestroyed(this.destroyRef),
      ).subscribe((job) => {
        if (job) this.job.set(job);
      });
    });
  }

  protected onTotpInput(event: Event): void {
    const target = event.target;
    if (!(target instanceof HTMLInputElement)) return;
    this.totpCode.set(target.value.replace(/\D/g, '').slice(0, 6));
  }

  protected stateLabel(state: SoftwareUninstallJob['state']): string {
    const th: Record<SoftwareUninstallJob['state'], string> = {
      QUEUED: 'รอ Worker รับงาน',
      CLAIMED: 'Worker รับงานแล้ว',
      RUNNING: 'กำลังถอนโปรแกรม',
      VERIFYING: 'กำลังรอการตรวจสอบอีกครั้ง',
      SUCCEEDED: 'ถอนโปรแกรมสำเร็จ',
      FAILED: 'ถอนโปรแกรมไม่สำเร็จ',
      UNKNOWN: 'ไม่สามารถยืนยันผลได้ — ห้ามลองซ้ำอัตโนมัติ',
    };
    const en: Record<SoftwareUninstallJob['state'], string> = {
      QUEUED: 'Queued',
      CLAIMED: 'Claimed by worker',
      RUNNING: 'Uninstalling',
      VERIFYING: 'Waiting for verification recheck',
      SUCCEEDED: 'Uninstalled',
      FAILED: 'Uninstall failed',
      UNKNOWN: 'Outcome unknown — automatic retry disabled',
    };
    return (this.isThai() ? th : en)[state];
  }

  protected isThai(): boolean {
    return this.language === 'th';
  }
}
