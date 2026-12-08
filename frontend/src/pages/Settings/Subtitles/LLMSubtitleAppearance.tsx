import { FunctionComponent } from "react";
import { ColorInput, SimpleGrid, Stack, Title } from "@mantine/core";
import { Check, CollapseBox, Number, Text } from "@/pages/Settings/components";
import {
  useBaseInput,
  useSettingValue,
} from "@/pages/Settings/utilities/hooks";
import styles from "./LLMSubtitleAppearance.module.scss";

const ColorSetting: FunctionComponent<{
  label: string;
  settingKey: string;
  fallback?: string;
}> = ({ fallback = "#FFFFFF", ...props }) => {
  const { value, update } = useBaseInput<{ label: string }, string>(props);

  return (
    <ColorInput
      label={props.label}
      value={value ?? fallback}
      format="hex"
      swatches={["#FFFFFF", "#FFFF80", "#FFE66D", "#7FDBFF", "#98FB98"]}
      onChange={update}
    />
  );
};

const LLMSubtitleAppearance: FunctionComponent = () => {
  const chineseFontName = useSettingValue<string>(
    "settings-translator-openai_ass_chinese_font_name",
  );
  const chineseFontSize = useSettingValue<number>(
    "settings-translator-openai_ass_chinese_font_size",
  );
  const chineseColor = useSettingValue<string>(
    "settings-translator-openai_ass_chinese_primary_color",
  );
  const chineseOutlineColor = useSettingValue<string>(
    "settings-translator-openai_ass_chinese_outline_color",
  );
  const chineseBold = useSettingValue<boolean>(
    "settings-translator-openai_ass_chinese_bold",
  );
  const chineseOutline = useSettingValue<number>(
    "settings-translator-openai_ass_chinese_outline",
  );
  const chineseShadow = useSettingValue<number>(
    "settings-translator-openai_ass_chinese_shadow",
  );
  const originalFontName = useSettingValue<string>(
    "settings-translator-openai_ass_original_font_name",
  );
  const originalFontSize = useSettingValue<number>(
    "settings-translator-openai_ass_original_font_size",
  );
  const originalColor = useSettingValue<string>(
    "settings-translator-openai_ass_original_primary_color",
  );
  const originalOutlineColor = useSettingValue<string>(
    "settings-translator-openai_ass_original_outline_color",
  );
  const originalBold = useSettingValue<boolean>(
    "settings-translator-openai_ass_original_bold",
  );
  const originalOutline = useSettingValue<number>(
    "settings-translator-openai_ass_original_outline",
  );
  const originalShadow = useSettingValue<number>(
    "settings-translator-openai_ass_original_shadow",
  );
  const margin = useSettingValue<number>(
    "settings-translator-openai_ass_bilingual_margin_v",
  );
  const culturalNotes = useSettingValue<boolean>(
    "settings-translator-openai_cultural_notes",
  );
  const noteFontName = useSettingValue<string>(
    "settings-translator-openai_ass_note_font_name",
  );
  const noteFontSize = useSettingValue<number>(
    "settings-translator-openai_ass_note_font_size",
  );
  const noteColor = useSettingValue<string>(
    "settings-translator-openai_ass_note_primary_color",
  );
  const noteOutlineColor = useSettingValue<string>(
    "settings-translator-openai_ass_note_outline_color",
  );
  const noteBold = useSettingValue<boolean>(
    "settings-translator-openai_ass_note_bold",
  );
  const noteOutline = useSettingValue<number>(
    "settings-translator-openai_ass_note_outline",
  );
  const noteShadow = useSettingValue<number>(
    "settings-translator-openai_ass_note_shadow",
  );
  const noteMargin = useSettingValue<number>(
    "settings-translator-openai_ass_note_margin_v",
  );

  const previewTextStyle = (
    fontSize: number | null | undefined,
    fontName: string | null | undefined,
    color: string | null | undefined,
    outlineColor: string | null | undefined,
    bold: boolean | null | undefined,
    outline: number | null | undefined,
    shadow: number | null | undefined,
    fallbackSize: number,
    fallbackColor: string,
  ) => ({
    color: color ?? fallbackColor,
    fontFamily: `${fontName || "sans-serif"}, sans-serif`,
    fontSize: Math.max(13, Math.min(38, (fontSize ?? fallbackSize) * 0.4)),
    fontWeight: bold ? 700 : 400,
    WebkitTextStroke: `${Math.max(0, (outline ?? 0) * 0.4)}px ${outlineColor ?? "#000000"}`,
    paintOrder: "stroke fill",
    textShadow:
      (shadow ?? 0) > 0
        ? `${(shadow ?? 0) * 0.8}px ${(shadow ?? 0) * 0.8}px ${(shadow ?? 0) * 0.8}px ${outlineColor ?? "#000000"}`
        : "none",
  });

  return (
    <Stack gap="md">
      <Check
        label="Save OpenAI-compatible LLM subtitles as styled ASS"
        settingKey="settings-translator-openai_styled_ass"
      />
      <CollapseBox indent settingKey="settings-translator-openai_styled_ass">
        <Check
          label="Add top-of-screen cultural and wordplay notes (Chinese ASS)"
          settingKey="settings-translator-openai_cultural_notes"
        />
        <div className={styles.preview} aria-label="Subtitle style preview">
          <div className={styles.shade} />
          {culturalNotes !== false && (
            <div
              className={styles.topNote}
              style={{
                top: `${Math.max(3, Math.min(20, (noteMargin ?? 30) / 8))}%`,
              }}
            >
              <span
                style={previewTextStyle(
                  noteFontSize,
                  noteFontName || chineseFontName,
                  noteColor,
                  noteOutlineColor,
                  noteBold ?? true,
                  noteOutline ?? 3,
                  noteShadow ?? 2,
                  46,
                  "#E6F4FF",
                )}
              >
                〔注〕“break a leg”为英语俚语，字面断腿，实指祝演出成功
              </span>
            </div>
          )}
          <div
            className={styles.caption}
            style={{
              bottom: `${Math.max(4, Math.min(24, (margin ?? 60) / 8))}%`,
            }}
          >
            <span
              style={previewTextStyle(
                chineseFontSize,
                chineseFontName,
                chineseColor,
                chineseOutlineColor,
                chineseBold,
                chineseOutline,
                chineseShadow,
                52,
                "#FFFF80",
              )}
            >
              我们应该趁天黑前离开。
            </span>
            <span
              style={previewTextStyle(
                originalFontSize,
                originalFontName,
                originalColor,
                originalOutlineColor,
                originalBold,
                originalOutline,
                originalShadow,
                32,
                "#FFFFFF",
              )}
            >
              We should leave before it gets dark.
            </span>
          </div>
        </div>

        <Title order={4}>Translated subtitle</Title>
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
          <Text
            label="Font family"
            settingKey="settings-translator-openai_ass_chinese_font_name"
          />
          <Number
            label="Font size"
            settingKey="settings-translator-openai_ass_chinese_font_size"
            min={12}
            max={120}
          />
          <ColorSetting
            label="Text color"
            settingKey="settings-translator-openai_ass_chinese_primary_color"
            fallback="#FFFF80"
          />
          <ColorSetting
            label="Outline color"
            settingKey="settings-translator-openai_ass_chinese_outline_color"
            fallback="#000000"
          />
          <Number
            label="Outline width"
            settingKey="settings-translator-openai_ass_chinese_outline"
            min={0}
            max={10}
          />
          <Number
            label="Shadow depth"
            settingKey="settings-translator-openai_ass_chinese_shadow"
            min={0}
            max={10}
          />
          <Check
            label="Bold text"
            settingKey="settings-translator-openai_ass_chinese_bold"
          />
        </SimpleGrid>

        <Title order={4}>Original subtitle</Title>
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
          <Text
            label="Font family"
            settingKey="settings-translator-openai_ass_original_font_name"
          />
          <Number
            label="Font size"
            settingKey="settings-translator-openai_ass_original_font_size"
            min={12}
            max={120}
          />
          <ColorSetting
            label="Text color"
            settingKey="settings-translator-openai_ass_original_primary_color"
          />
          <ColorSetting
            label="Outline color"
            settingKey="settings-translator-openai_ass_original_outline_color"
            fallback="#000000"
          />
          <Number
            label="Outline width"
            settingKey="settings-translator-openai_ass_original_outline"
            min={0}
            max={10}
          />
          <Number
            label="Shadow depth"
            settingKey="settings-translator-openai_ass_original_shadow"
            min={0}
            max={10}
          />
          <Check
            label="Bold text"
            settingKey="settings-translator-openai_ass_original_bold"
          />
        </SimpleGrid>

        <Number
          label="Bottom margin"
          settingKey="settings-translator-openai_ass_bilingual_margin_v"
          min={0}
          max={300}
        />

        <CollapseBox indent settingKey="settings-translator-openai_cultural_notes">
          <Title order={4}>Cultural note</Title>
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
            <Text
              label="Font family"
              settingKey="settings-translator-openai_ass_note_font_name"
            />
            <Number
              label="Font size"
              settingKey="settings-translator-openai_ass_note_font_size"
              min={16}
              max={100}
            />
            <ColorSetting
              label="Text color"
              settingKey="settings-translator-openai_ass_note_primary_color"
              fallback="#E6F4FF"
            />
            <ColorSetting
              label="Outline color"
              settingKey="settings-translator-openai_ass_note_outline_color"
              fallback="#000000"
            />
            <Number
              label="Outline width"
              settingKey="settings-translator-openai_ass_note_outline"
              min={0}
              max={10}
            />
            <Number
              label="Shadow depth"
              settingKey="settings-translator-openai_ass_note_shadow"
              min={0}
              max={10}
            />
            <Number
              label="Top margin"
              settingKey="settings-translator-openai_ass_note_margin_v"
              min={0}
              max={300}
            />
            <Check
              label="Bold text"
              settingKey="settings-translator-openai_ass_note_bold"
            />
          </SimpleGrid>
        </CollapseBox>
      </CollapseBox>
    </Stack>
  );
};

export default LLMSubtitleAppearance;
