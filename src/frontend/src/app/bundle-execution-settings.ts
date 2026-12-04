import { Component, Input, inject, signal } from '@angular/core';
import { ChatApi, BundleExecutionSettings, BundleExecutionSettingsChallenge, UiLanguage } from './chat/chat-api';

@Component({
  selector: 'app-bundle-execution-settings',
  standalone: true,
  template: `
    <section class="execution-settings" aria-labelledby="bundle-execution-title">
      <header class="heading">
        <div>
          <p class="eyebrow">P6-612 · LIVE EXECUTION</p>
          <h2 id="bundle-execution-title">{{ isThai() ? 'ควบคุมการติดตั้งจริง' : 'Live installation control' }}</h2>
          <p class="description">{{ isThai() ? 'เปิดหรือหยุดการส่งรายการติดตั้งจาก Bundle ได้ที่นี่' : 'Control whether approved bundles may dispatch installation jobs.' }}</p>
        </div>
        <span class="state" [class.state-on]="enabled() && available()" [class.state-unavailable]="!loading() && !available()">
          {{ loading() ? (isThai() ? 'กำลังโหลด' : 'Loading') : (!available() ? (enabled() ? (isThai() ? 'ON · ไม่พร้อม' : 'ON · Unavailable') : (isThai() ? 'ไม่พร้อมใช้งาน' : 'Unavailable')) : (enabled() ? 'ON' : 'OFF')) }}
        </span>
      </header>

      <div class="control-row">
        <div class="control-copy">
          <strong>{{ isThai() ? 'อนุญาตให้ Bundle เริ่มติดตั้งจริง' : 'Allow live bundle installation' }}</strong>
          <small>{{ controlDescription() }}</small>
        </div>
        <button
          type="button"
          class="switch"
          role="switch"
          [attr.aria-checked]="enabled()"
          [attr.aria-label]="isThai() ? 'เปิดหรือปิดการติดตั้งจริงของ Bundle' : 'Toggle live bundle installation'"
          [disabled]="loading() || busy() || (!available() && !enabled())"
          (click)="requestToggle()">
          <span class="switch-track"><span class="switch-thumb"></span></span>
        </button>
      </div>

      @if (challenge(); as pending) {
        <div class="confirmation" aria-labelledby="bundle-toggle-confirm-title">
          <h3 id="bundle-toggle-confirm-title">
            {{ pending.enabled
              ? (isThai() ? 'ยืนยันเปิดการติดตั้งจริง' : 'Confirm live installation')
              : (isThai() ? 'ยืนยันปิดการติดตั้งจริง' : 'Confirm turning live installation off') }}
          </h3>
          <p>{{ pending.enabled
            ? (isThai() ? 'เมื่อเปิดแล้ว Bundle ที่ผ่านการอนุมัติและตรวจสอบครบจะเริ่มติดตั้งตามลำดับ' : 'Verified and approved bundles may begin sequential installation.')
            : (isThai() ? 'ระบบจะหยุดส่งรายการใหม่ รายการที่เริ่มทำงานแล้วจะไม่ถูกยกเลิกกลางคัน' : 'No new bundle item will be dispatched. An item already in progress will not be force-cancelled.') }}</p>
          <label for="bundle-toggle-totp">{{ isThai() ? 'รหัส Authenticator (TOTP)' : 'Authenticator code (TOTP)' }}</label>
          <input
            id="bundle-toggle-totp"
            type="text"
            inputmode="numeric"
            autocomplete="one-time-code"
            maxlength="8"
            [value]="totpCode()"
            [disabled]="busy()"
            (input)="setTotp($any($event.target).value)"
            [placeholder]="isThai() ? 'กรอกรหัส 6 หลัก' : 'Enter your 6-digit code'"
          />
          <div class="actions">
            <button type="button" class="primary" [disabled]="busy() || !validTotp()" (click)="confirmToggle()">
              {{ busy() ? (isThai() ? 'กำลังยืนยัน...' : 'Confirming...') : (isThai() ? 'ยืนยันด้วย TOTP' : 'Confirm with TOTP') }}
            </button>
            <button type="button" class="secondary" [disabled]="busy()" (click)="cancelToggle()">
              {{ isThai() ? 'ยกเลิก' : 'Cancel' }}
            </button>
          </div>
          <small class="expiry">{{ isThai() ? 'คำขอยืนยันหมดอายุภายใน 2 นาที' : 'This confirmation expires in 2 minutes.' }}</small>
        </div>
      }

      @if (!loading() && !available() && !enabled()) {
        <button type="button" class="secondary retry" [disabled]="busy()" (click)="retryLoad()">
          {{ isThai() ? 'ลองอ่านสถานะอีกครั้ง' : 'Retry status check' }}
        </button>
      }
      @if (error()) { <p class="feedback error" role="alert">{{ error() }}</p> }
      @if (message()) { <p class="feedback" role="status" aria-live="polite">{{ message() }}</p> }
      <p class="safety-note">
        {{ isThai()
          ? 'การเปลี่ยนสวิตช์ต้องยืนยัน TOTP ทุกครั้ง และแต่ละ Bundle ยังต้องอนุมัติด้วย TOTP แยกต่างหาก พร้อมตรวจสอบ Publisher/Release ตามเดิม'
          : 'Every switch change requires TOTP. Each bundle still requires its own TOTP approval and existing publisher/release verification.' }}
      </p>
    </section>
  `,
  styles: [`
    :host{display:block;min-width:0}
    .execution-settings{padding:18px 20px;border:1px solid var(--line,#dfe8e3);border-radius:13px;background:var(--surface,#fff);color:var(--ink,#1d302d)}
    .heading,.control-row{display:flex;align-items:flex-start;justify-content:space-between;gap:16px}
    .eyebrow{margin:0 0 5px;color:var(--muted,#71817b);font-size:10px;font-weight:800;letter-spacing:.13em}
    h2{margin:0;font-size:16px;letter-spacing:-.02em}
    .description{margin:5px 0 0;color:var(--muted,#71817b);font-size:12px;line-height:1.55}
    .state{flex:none;padding:5px 9px;border:1px solid var(--line,#dfe8e3);border-radius:6px;background:var(--active,#edf3ef);font-size:10px;font-weight:800;letter-spacing:.05em}
    .state-on{border-color:#b8d7c2;background:#eaf4ed;color:#28634b}
    .state-unavailable{border-color:#e5d6b8;background:#fbf5e8;color:#85652e}
    .control-row{align-items:center;margin-top:16px;padding-top:14px;border-top:1px solid var(--line,#dfe8e3)}
    .control-copy{display:grid;gap:4px;min-width:0}
    .control-copy strong{font-size:13px}
    .control-copy small{color:var(--muted,#71817b);font-size:11px;line-height:1.5}
    .switch{display:flex;flex:none;align-items:center;justify-content:center;min-width:56px;min-height:44px;border:0;padding:4px;background:transparent;cursor:pointer}
    .switch:focus-visible,input:focus-visible,button:focus-visible{outline:3px solid #82a991;outline-offset:3px}
    .switch:disabled{opacity:.5;cursor:not-allowed}
    .switch-track{display:flex;align-items:center;width:46px;height:26px;padding:3px;border-radius:99px;background:#9aa7a1;transition:background .15s ease}
    .switch[aria-checked=true] .switch-track{background:#285d50}
    .switch-thumb{width:20px;height:20px;border-radius:50%;background:#fff;box-shadow:0 1px 3px #0003;transition:transform .15s ease}
    .switch[aria-checked=true] .switch-thumb{transform:translateX(20px)}
    .confirmation{margin-top:14px;padding:14px;border-left:3px solid #a77b36;background:var(--active,#f1f5f2)}
    h3{margin:0;font-size:13px}
    .confirmation p,.safety-note{font-size:11px;line-height:1.6;color:var(--muted,#66756e)}
    .confirmation p{margin:6px 0 12px}
    label{display:block;margin-bottom:6px;font-size:11px;font-weight:700}
    input{box-sizing:border-box;width:100%;max-width:260px;padding:10px 11px;border:1px solid var(--line-strong,#cbd7d0);border-radius:8px;background:var(--surface,#fff);color:var(--ink,#1d302d);font:inherit;font-size:14px;letter-spacing:.12em}
    .actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
    .actions button{padding:9px 12px;border:1px solid transparent;border-radius:7px;font:inherit;font-size:11px;font-weight:700;cursor:pointer}
    .primary{background:#285d50;color:#fff}
    .secondary{border-color:var(--line,#dfe8e3)!important;background:var(--surface,#fff);color:var(--ink,#1d302d)}
    .actions button:disabled{opacity:.5;cursor:not-allowed}
    .expiry{display:block;margin-top:8px;color:var(--muted,#71817b);font-size:10px}
    .feedback{margin:10px 0 0;font-size:11px;line-height:1.5}
    .retry{margin-top:10px;padding:8px 11px;border:1px solid var(--line,#dfe8e3);border-radius:7px;background:var(--surface,#fff);color:var(--ink,#1d302d);font:inherit;font-size:11px;font-weight:700;cursor:pointer}
    .error{color:#b54747}
    .safety-note{margin:12px 0 0;padding-top:10px;border-top:1px solid var(--line,#dfe8e3)}
    @media(max-width:520px){.execution-settings{padding:15px}.heading{gap:8px}.control-copy strong{font-size:12px}}
    @media(prefers-reduced-motion:reduce){.switch-track,.switch-thumb{transition:none}}
    @media(prefers-color-scheme:dark){.state-on{border-color:#496a58;background:#2a4437;color:#bfe0cb}.state-unavailable{border-color:#665638;background:#3a3325;color:#e4c78f}}
  `],
})
export class BundleExecutionSettingsComponent {
  private readonly api = inject(ChatApi);
  @Input() language: UiLanguage = 'th';
  protected readonly enabled = signal(false);
  protected readonly available = signal(false);
  protected readonly loading = signal(true);
  protected readonly busy = signal(false);
  protected readonly challenge = signal<BundleExecutionSettingsChallenge | null>(null);
  protected readonly totpCode = signal('');
  protected readonly error = signal('');
  protected readonly message = signal('');

  constructor() { this.load(); }

  protected controlDescription(): string {
    if (this.loading()) {
      return this.isThai() ? 'กำลังอ่านสถานะจาก Backend...' : 'Reading status from the backend...';
    }
    if (this.busy() && !this.challenge()) {
      return this.isThai() ? 'กำลังสร้างคำขอยืนยัน...' : 'Preparing the confirmation...';
    }
    if (!this.available()) {
      if (this.enabled()) {
        return this.isThai()
          ? 'ตั้งค่าเปิดอยู่ แต่ Coordinator ยังไม่พร้อม ระบบจึงยังไม่ส่งรายการติดตั้ง'
          : 'The setting is ON, but the coordinator is unavailable; no items can dispatch.';
      }
      return this.isThai() ? 'Backend หรือ Coordinator ยังไม่พร้อม' : 'Backend or coordinator is not ready.';
    }
    return this.enabled()
      ? (this.isThai()
        ? 'ระบบอนุญาตให้ Bundle ที่อนุมัติแล้วส่งรายการติดตั้งได้'
        : 'Approved bundles may dispatch installation items.')
      : (this.isThai()
        ? 'ระบบจะไม่เริ่มรายการติดตั้งจาก Bundle'
        : 'Bundle items will not be dispatched.');
  }

  protected isThai(): boolean { return this.language === 'th'; }
  protected validTotp(): boolean { return /^[0-9]{6,8}$/.test(this.totpCode()); }

  protected requestToggle(): void {
    if (this.busy() || this.loading()) return;
    const target = !this.enabled();
    if (target && !this.available()) return;
    this.busy.set(true);
    this.error.set('');
    this.message.set('');
    this.api.createBundleExecutionSettingsChallenge(target).subscribe({
      next: (result) => {
        this.challenge.set(result);
        this.totpCode.set('');
        this.busy.set(false);
      },
      error: () => {
        this.error.set(this.isThai() ? 'สร้างคำขอยืนยันไม่ได้ กรุณาตรวจสอบการเข้าสู่ระบบและ Authenticator' : 'Could not create the confirmation. Check sign-in and authenticator status.');
        this.busy.set(false);
        this.load();
      },
    });
  }

  protected setTotp(value: string): void { this.totpCode.set(value.replace(/[^0-9]/g, '').slice(0, 8)); }

  protected confirmToggle(): void {
    const pending = this.challenge();
    if (!pending || this.busy() || !this.validTotp()) return;
    this.busy.set(true);
    this.error.set('');
    this.api.confirmBundleExecutionSettings(pending.action_id, pending.challenge_id, pending.enabled, pending.expected_enabled, this.totpCode()).subscribe({
      next: (result) => {
        this.enabled.set(result.enabled);
        this.available.set(result.available);
        this.challenge.set(null);
        this.totpCode.set('');
        this.message.set(this.isThai()
          ? (result.enabled ? 'เปิดการติดตั้งจริงแล้ว' : 'ปิดการติดตั้งจริงแล้ว')
          : (result.enabled ? 'Live installation enabled.' : 'Live installation disabled.'));
        this.busy.set(false);
      },
      error: () => {
        this.challenge.set(null);
        this.totpCode.set('');
        this.error.set(this.isThai() ? 'ยืนยันไม่สำเร็จ คำขออาจหมดอายุหรือสถานะเปลี่ยนแล้ว กรุณาโหลดสถานะใหม่และขอรหัสยืนยันอีกครั้ง' : 'Confirmation failed, expired, or the setting changed. Reload the status and request a new challenge.');
        this.busy.set(false);
        this.load();
      },
    });
  }

  protected retryLoad(): void {
    if (this.loading() || this.busy()) return;
    this.error.set('');
    this.message.set('');
    this.load();
  }

  protected cancelToggle(): void {
    if (this.busy()) return;
    this.challenge.set(null);
    this.totpCode.set('');
    this.error.set('');
  }

  private load(): void {
    this.loading.set(true);
    this.api.getBundleExecutionSettings().subscribe({
      next: (result: BundleExecutionSettings) => {
        this.enabled.set(result.enabled);
        this.available.set(result.available);
        this.loading.set(false);
      },
      error: () => {
        this.available.set(false);
        this.error.set(this.isThai() ? 'อ่านสถานะการติดตั้งจริงไม่ได้ ระบบจะปิดการควบคุมไว้จนกว่าจะเชื่อมต่อ Backend ได้' : 'Live installation status is unavailable. Controls remain disabled until the backend responds.');
        this.loading.set(false);
      },
    });
  }
}
