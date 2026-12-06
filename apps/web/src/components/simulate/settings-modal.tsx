'use client';

import React, { useEffect, useState } from 'react';
import type { SimulationSettings } from '@/lib/api/queries/simulations';
import { DEFAULT_UNIVERSE, UNIVERSE_OPTIONS } from '@/lib/universes';
import { TooltipWbs } from '@/components/data/tooltip-wbs';
import { SelectPortalMenu } from './select-portal-menu';
import { useDomDropdown } from './use-dom-dropdown';

export interface SettingsModalProps {
  open: boolean;
  settings: SimulationSettings;
  onApply: (settings: SimulationSettings) => void;
  onClose: () => void;
}

export const MAC_DINH_SETTINGS: SimulationSettings = {
  delay: 1,
  decay: 0,
  truncation: 0.08,
  neutralization: 'market',
  pasteurize: 'on',
  nan_handling: 'off',
  book_size: 20_000_000,
  test_period_years: 0,
  universe: DEFAULT_UNIVERSE,
};

export const KHOA_LUU_TRU = 'alpha.simulate.defaultSettings';

export function docSettingsDaLuu(): SimulationSettings {
  try {
    const raw = window.localStorage.getItem(KHOA_LUU_TRU);
    if (!raw) return MAC_DINH_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<SimulationSettings>;
    return {
      ...MAC_DINH_SETTINGS,
      ...parsed,
    };
  } catch {
    return MAC_DINH_SETTINGS;
  }
}

function ghiSettingsMacDinh(settings: SimulationSettings) {
  try {
    window.localStorage.setItem(KHOA_LUU_TRU, JSON.stringify(settings));
  } catch {
  }
}

const NEUTRALIZATION_OPTIONS = [
  { value: 'none', label: 'None' },
  { value: 'market', label: 'Market' },
  { value: 'sector', label: 'Sector' },
  { value: 'industry', label: 'Industry' },
];

const PASTEURIZE_OPTIONS = [
  { value: 'on', label: 'On' },
  { value: 'off', label: 'Off' },
];

const NAN_HANDLING_OPTIONS = [
  { value: 'on', label: 'On' },
  { value: 'off', label: 'Off' },
];

export function SettingsModal({ open, settings, onApply, onClose }: SettingsModalProps) {
  const ddLanguage = useDomDropdown<HTMLButtonElement>();
  const ddInstrumentType = useDomDropdown<HTMLButtonElement>();
  const ddRegion = useDomDropdown<HTMLButtonElement>();
  const ddDelay = useDomDropdown<HTMLButtonElement>();
  const ddUniverse = useDomDropdown<HTMLButtonElement>();
  const ddNeutralization = useDomDropdown<HTMLButtonElement>();
  const ddPasteurize = useDomDropdown<HTMLButtonElement>();
  const ddUnitHandling = useDomDropdown<HTMLButtonElement>();
  const ddNanHandling = useDomDropdown<HTMLButtonElement>();

  const [formState, setFormState] = useState<SimulationSettings>(settings);
  const [decayStr, setDecayStr] = useState<string>(String(settings.decay ?? 0));
  const [truncationStr, setTruncationStr] = useState<string>(String(settings.truncation ?? 0.08));
  const [testPeriodYearsStr, setTestPeriodYearsStr] = useState<string>(
    String(settings.test_period_years ?? 0),
  );

  useEffect(() => {
    setFormState(settings);
    setDecayStr(String(settings.decay ?? 0));
    setTruncationStr(String(settings.truncation ?? 0.08));
    setTestPeriodYearsStr(String(settings.test_period_years ?? 0));
  }, [settings, open]);

  if (!open) return null;

  const parsedDecay = Number(decayStr);
  const isDecayValid =
    decayStr.trim() !== '' && Number.isInteger(parsedDecay) && parsedDecay >= 0;

  const parsedYears = Number(testPeriodYearsStr);
  const isYearsValid =
    testPeriodYearsStr.trim() !== '' &&
    Number.isInteger(parsedYears) &&
    parsedYears >= 0 &&
    parsedYears <= 5;

  const parsedTruncation = Number(truncationStr);
  const isTruncationValid =
    truncationStr.trim() !== '' &&
    !isNaN(parsedTruncation) &&
    parsedTruncation >= 0 &&
    parsedTruncation <= 1;

  const hopLe = isYearsValid && isDecayValid && isTruncationValid;

  const getResolvedSettings = (): SimulationSettings => ({
    ...formState,
    decay: parsedDecay,
    truncation: parsedTruncation,
    test_period_years: parsedYears,
  });

  const handleApply = () => {
    if (!hopLe) return;
    const resolved = getResolvedSettings();
    onApply(resolved);
    onClose();
  };

  const handleSaveAsDefault = () => {
    if (!hopLe) return;
    const resolved = getResolvedSettings();
    ghiSettingsMacDinh(resolved);
    onApply(resolved);
    onClose();
  };

  return (
    <div
      className="ui popup bottom center basic transition visible editor-top-bar-left__settings-popup"
      data-testid="settings-panel"
      style={{
        position: 'absolute',
        top: '100%',
        left: 27,
        zIndex: 100,
        display: 'block',
      }}
    >
      <button
        type="button"
        onClick={onClose}
        className="ui button code-editor-settings__close--button"
        aria-label="Close"
      />

      <div className="ui grid simulate__settings">
        <div className="sixteen wide mobile sixteen wide computer column">
          <div className="code-editor-settings__form-header">
            Simulation 1 &nbsp;
            <span id="editor-settings-subtitle">Settings</span>
          </div>
        </div>

        <div className="eight wide mobile eight wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Language</span>
              </div>
              <TooltipWbs id="language" />
            </div>
            <button
              ref={ddLanguage.ref}
              type="button"
              id="language"
              data-testid="setting-language"
              onClick={ddLanguage.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              Fast Expression
            </button>
            <SelectPortalMenu
              open={ddLanguage.open}
              anchorRef={ddLanguage.ref}
              menuRef={ddLanguage.menuRef}
              options={[{ value: 'Fast Expression', label: 'Fast Expression' }]}
              selectedValue="Fast Expression"
              onSelect={() => ddLanguage.setOpen(false)}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile eight wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Instrument Type</span>
              </div>
              <TooltipWbs id="instrument-type" />
            </div>
            <button
              ref={ddInstrumentType.ref}
              type="button"
              id="instrumentType"
              data-testid="setting-instrument-type"
              onClick={ddInstrumentType.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              Equity
            </button>
            <SelectPortalMenu
              open={ddInstrumentType.open}
              anchorRef={ddInstrumentType.ref}
              menuRef={ddInstrumentType.menuRef}
              options={[{ value: 'Equity', label: 'Equity' }]}
              selectedValue="Equity"
              onSelect={() => ddInstrumentType.setOpen(false)}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Region</span>
              </div>
              <TooltipWbs id="region" />
            </div>
            <button
              ref={ddRegion.ref}
              type="button"
              id="region"
              data-testid="setting-region"
              onClick={ddRegion.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              USA
            </button>
            <SelectPortalMenu
              open={ddRegion.open}
              anchorRef={ddRegion.ref}
              menuRef={ddRegion.menuRef}
              options={[{ value: 'USA', label: 'USA' }]}
              selectedValue="USA"
              onSelect={() => ddRegion.setOpen(false)}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className="code-editor-settings__form-element code-editor-settings__form-element--code-editor-settings__form-element--half">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Delay</span>
              </div>
              <TooltipWbs id="delay" />
            </div>
            <button
              ref={ddDelay.ref}
              type="button"
              id="delay"
              data-testid="setting-delay"
              onClick={ddDelay.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              1
            </button>
            <SelectPortalMenu
              open={ddDelay.open}
              anchorRef={ddDelay.ref}
              menuRef={ddDelay.menuRef}
              options={[{ value: '1', label: '1' }]}
              selectedValue="1"
              onSelect={() => ddDelay.setOpen(false)}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile eight wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Universe</span>
              </div>
              <TooltipWbs id="universe" />
            </div>
            <button
              ref={ddUniverse.ref}
              type="button"
              id="universe"
              data-testid="setting-universe"
              onClick={ddUniverse.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              {formState.universe}
            </button>
            <SelectPortalMenu
              open={ddUniverse.open}
              anchorRef={ddUniverse.ref}
              menuRef={ddUniverse.menuRef}
              options={UNIVERSE_OPTIONS.map((opt) => ({ value: opt, label: opt }))}
              selectedValue={formState.universe ?? ''}
              onSelect={(value) => {
                setFormState({ ...formState, universe: value });
                ddUniverse.setOpen(false);
              }}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile eight wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Neutralization</span>
              </div>
              <TooltipWbs id="neutralization" />
            </div>
            <button
              ref={ddNeutralization.ref}
              type="button"
              id="neutralization"
              data-testid="setting-neutralization"
              onClick={ddNeutralization.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              {NEUTRALIZATION_OPTIONS.find((o) => o.value === formState.neutralization)?.label ??
                formState.neutralization}
            </button>
            <SelectPortalMenu
              open={ddNeutralization.open}
              anchorRef={ddNeutralization.ref}
              menuRef={ddNeutralization.menuRef}
              options={NEUTRALIZATION_OPTIONS}
              selectedValue={formState.neutralization ?? ''}
              onSelect={(value) => {
                setFormState({ ...formState, neutralization: value });
                ddNeutralization.setOpen(false);
              }}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className={`code-editor-settings__form-element ${!isDecayValid ? 'code-editor-settings__form-element--error' : ''}`}>
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Decay</span>
              </div>
              <TooltipWbs id="decay" />
            </div>
            <div className={`ui transparent input code-editor-settings__form-element-input ${!isDecayValid ? 'error' : ''}`}>
              <input
                type="text"
                inputMode="numeric"
                data-testid="setting-decay"
                value={decayStr}
                onChange={(e) => setDecayStr(e.target.value)}
              />
            </div>
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className={`code-editor-settings__form-element ${!isTruncationValid ? 'code-editor-settings__form-element--error' : ''}`}>
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Truncation</span>
              </div>
              <TooltipWbs id="truncation" />
            </div>
            <div className={`ui transparent input code-editor-settings__form-element-input ${!isTruncationValid ? 'error' : ''}`}>
              <input
                type="text"
                inputMode="decimal"
                data-testid="setting-truncation"
                value={truncationStr}
                onChange={(e) => setTruncationStr(e.target.value)}
              />
            </div>
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Pasteurization</span>
              </div>
              <TooltipWbs id="pasteurization" />
            </div>
            <button
              ref={ddPasteurize.ref}
              type="button"
              id="pasteurization"
              data-testid="setting-pasteurize"
              onClick={ddPasteurize.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              {formState.pasteurize === 'on' ? 'On' : 'Off'}
            </button>
            <SelectPortalMenu
              open={ddPasteurize.open}
              anchorRef={ddPasteurize.ref}
              menuRef={ddPasteurize.menuRef}
              options={PASTEURIZE_OPTIONS}
              selectedValue={formState.pasteurize ?? ''}
              onSelect={(value) => {
                setFormState({ ...formState, pasteurize: value });
                ddPasteurize.setOpen(false);
              }}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Unit Handling</span>
              </div>
              <TooltipWbs id="unit-handling" />
            </div>
            <button
              ref={ddUnitHandling.ref}
              type="button"
              id="unitHandling"
              data-testid="setting-unit-handling"
              onClick={ddUnitHandling.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              Verify
            </button>
            <SelectPortalMenu
              open={ddUnitHandling.open}
              anchorRef={ddUnitHandling.ref}
              menuRef={ddUnitHandling.menuRef}
              options={[{ value: 'Verify', label: 'Verify' }]}
              selectedValue="Verify"
              onSelect={() => ddUnitHandling.setOpen(false)}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className="code-editor-settings__form-element">
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Nan Handling</span>
              </div>
              <TooltipWbs id="nan-handling" />
            </div>
            <button
              ref={ddNanHandling.ref}
              type="button"
              id="nanHandling"
              data-testid="setting-nan-handling"
              onClick={ddNanHandling.toggle}
              className="code-editor-settings__form-element-dropdown dropdown-custom"
            >
              {formState.nan_handling === 'on' ? 'On' : 'Off'}
            </button>
            <SelectPortalMenu
              open={ddNanHandling.open}
              anchorRef={ddNanHandling.ref}
              menuRef={ddNanHandling.menuRef}
              options={NAN_HANDLING_OPTIONS}
              selectedValue={formState.nan_handling ?? ''}
              onSelect={(value) => {
                setFormState({ ...formState, nan_handling: value });
                ddNanHandling.setOpen(false);
              }}
              contentClassName="select-portal__content--simulate-settings"
            />
          </div>
        </div>

        <div className="eight wide mobile four wide computer column">
          <div className={`code-editor-settings__form-element ${!isYearsValid ? 'code-editor-settings__form-element--error' : ''}`}>
            <div className="code-editor-settings__form-element-label">
              <div className="code-editor-settings__form-element-label-name">
                <span>Test period</span>
              </div>
              <TooltipWbs id="test-period" />
            </div>
            <div className="code-editor-settings__iso-period">
              <div className={`ui right labeled transparent input code-editor-settings__form-element-input code-editor-settings__form-element-input--test-period ${!isYearsValid ? 'error' : ''}`}>
                <input
                  type="text"
                  inputMode="numeric"
                  data-testid="setting-test-period-years"
                  value={testPeriodYearsStr}
                  onChange={(e) => setTestPeriodYearsStr(e.target.value)}
                />
                <div className="label code-editor-settings__form-element-label">
                  <div className="code-editor-settings__form-element-label-name">
                    <span>Years</span>
                  </div>
                </div>
              </div>
              <div className="ui right labeled transparent input code-editor-settings__form-element-input code-editor-settings__form-element-input--test-period">
                <input
                  type="text"
                  data-testid="setting-test-period-months"
                  value="0"
                  disabled
                  readOnly
                />
                <div className="label code-editor-settings__form-element-label">
                  <div className="code-editor-settings__form-element-label-name">
                    <span>Months</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        {!hopLe && (
          <div className="sixteen wide mobile sixteen wide computer column">
            <p className="pb-2 text-[11px]" style={{ color: '#ef8f8f' }}>
              Giá trị không hợp lệ: decay là số nguyên ≥ 0, truncation trong [0, 1], test period 0-5 năm.
            </p>
          </div>
        )}

        <div className="sixteen wide mobile sixteen wide computer column">
          <div className="code-editor-settings__form-div">
            <button
              type="button"
              onClick={handleSaveAsDefault}
              disabled={!hopLe}
              className="ui button button--primary button--hsx"
            >
              Save as Default
            </button>
            <button
              type="button"
              onClick={handleApply}
              disabled={!hopLe}
              className="ui button button--lg"
            >
              <span>Apply</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
