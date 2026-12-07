import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme } from '../theme';
import { authenticatedGet, authenticatedPost, authenticatedRequest } from '../services/auth';
import { getUserInitials, useAuth } from '../store/authStore';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
  intent?: string | null;
  grounded_metrics?: unknown;
  audited?: boolean;
  audit_retries?: number;
  tools_used?: string[];
  disclaimer?: string;
}

interface ChatResponse {
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  intent: string;
  grounded_metrics: unknown;
  audited?: boolean;
  audit_retries?: number;
  tools_used?: string[];
  disclaimer?: string;
}

interface GroundedEntry {
  label: string;
  value: string;
}

const QUICK_PROMPTS = [
  'How is my cash flow this month?',
  'Any unusual spending anomalies?',
  'Forecast my next month expenses',
  'Can I afford a ₹15,000 Shopping purchase?',
  'Am I on track for my savings goals?',
];

function messageTime(isoDate: string): string {
  const date = new Date(isoDate);
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
}

function getGroundedEntries(value: unknown, path = ''): GroundedEntry[] {
  if (value === null || value === undefined) return [];
  if (Array.isArray(value)) {
    return value.flatMap((item, index) => getGroundedEntries(item, `${path}[${index + 1}]`));
  }
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>).flatMap(([key, item]) =>
      getGroundedEntries(item, path ? `${path}.${key}` : key),
    );
  }
  if (typeof value !== 'string' && typeof value !== 'number' && typeof value !== 'boolean') return [];
  return [{ label: path.replace(/[._]/g, ' '), value: String(value) }];
}

function formatIntent(intent: string | null | undefined): string | null {
  if (!intent) return null;
  return intent.replace(/_/g, ' ').toUpperCase();
}

function getSynthesisMode(value: unknown): 'gemini_grounded' | 'deterministic_fallback' | null {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return null;
  const mode = (value as Record<string, unknown>).synthesis_mode;
  return mode === 'gemini_grounded' || mode === 'deterministic_fallback' ? mode : null;
}

export default function FinAIScreen() {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const { user } = useAuth();
  const navigation = useNavigation<any>();
  const messagesScrollRef = useRef<React.ElementRef<typeof ScrollView>>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputText, setInputText] = useState('');
  const [keyboardVisible, setKeyboardVisible] = useState(false);
  const [isTyping, setIsTyping] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);
  const [retryMessage, setRetryMessage] = useState<{ query: string; optimisticId: string } | null>(null);
  const [clearing, setClearing] = useState(false);
  const [expandedMetrics, setExpandedMetrics] = useState<Record<string, boolean>>({});

  useEffect(() => {
    const showSubscription = Keyboard.addListener('keyboardDidShow', () => setKeyboardVisible(true));
    const hideSubscription = Keyboard.addListener('keyboardDidHide', () => setKeyboardVisible(false));
    return () => {
      showSubscription.remove();
      hideSubscription.remove();
    };
  }, []);

  const openProfile = () => {
    const parent = navigation.getParent?.();
    if (parent) {
      parent.navigate('Profile');
    } else {
      navigation.navigate('Profile');
    }
  };

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const history = await authenticatedGet<ChatMessage[]>('/finai/history');
      setMessages(history);
    } catch (error) {
      setHistoryError(error instanceof Error ? error.message : 'Could not load chat history.');
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      void loadHistory();
    }, [loadHistory]),
  );

  const submitMessage = useCallback(async (query: string, optimisticId: string) => {
    setIsTyping(true);
    setSendError(null);
    try {
      const trimmedQuery = query.trim();
      const response = await authenticatedPost<ChatResponse>(
        '/finai/chat',
        { message: trimmedQuery },
        { timeoutMs: 30000 },
      );
      setMessages((current) => [
        ...current.filter((message) => message.id !== optimisticId),
        response.user_message,
        {
          ...response.assistant_message,
          intent: response.intent || response.assistant_message.intent,
          grounded_metrics:
            response.assistant_message.grounded_metrics ?? response.grounded_metrics,
          audited: response.audited ?? response.assistant_message.audited,
          audit_retries: response.audit_retries ?? response.assistant_message.audit_retries,
          tools_used: response.tools_used ?? response.assistant_message.tools_used,
          disclaimer: response.disclaimer ?? response.assistant_message.disclaimer,
        },
      ]);
      setRetryMessage(null);
    } catch (error) {
      setSendError(error instanceof Error ? error.message : 'Could not send this message.');
      setRetryMessage({ query, optimisticId });
    } finally {
      setIsTyping(false);
    }
  }, []);

  const handleSend = useCallback((textToSend?: string) => {
    if (isTyping) return;
    const query = (textToSend ?? inputText).trim();
    if (!query) return;

    const optimisticId = `pending-${Date.now()}`;
    setMessages((current) => [
      ...current,
      {
        id: optimisticId,
        role: 'user',
        content: query,
        created_at: new Date().toISOString(),
      },
    ]);
    setInputText('');
    void submitMessage(query, optimisticId);
  }, [inputText, isTyping, submitMessage]);

  const clearHistory = useCallback(() => {
    Alert.alert('Clear chat history?', 'This permanently deletes your saved FinAI conversation.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Clear',
        style: 'destructive',
        onPress: () => {
          setClearing(true);
          setHistoryError(null);
          void authenticatedRequest<void>('/finai/history', { method: 'DELETE' })
            .then(() => {
              setMessages([]);
              setSendError(null);
              setRetryMessage(null);
              setExpandedMetrics({});
            })
            .catch((error: unknown) => {
              setHistoryError(error instanceof Error ? error.message : 'Could not clear chat history.');
            })
            .finally(() => setClearing(false));
        },
      },
    ]);
  }, []);

  return (
    <KeyboardAvoidingView
      style={[styles.container, { backgroundColor: colors.background, paddingTop: insets.top }]}
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
    >
      <View style={[styles.header, { backgroundColor: colors.surface, borderBottomColor: colors.border }]}>
        <View style={styles.headerLeft}>
          <View style={[styles.aiBadge, { backgroundColor: colors.secondaryContainerBg }]}>
            <Text style={[styles.aiBadgeIcon, { color: colors.accentLavender }]}>✦</Text>
          </View>
          <View>
            <View style={styles.titleRow}>
              <Text style={[styles.title, { color: colors.textPrimary }]}>FinAI Assistant</Text>
              <View style={[styles.modelPill, { backgroundColor: colors.surfaceContainerHigh }]}>
                <View style={[styles.pulseDot, { backgroundColor: colors.primary }]} />
                <Text style={[styles.modelPillText, { color: colors.primary }]}>GROUNDED</Text>
              </View>
            </View>
            <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
              Account-grounded financial assistant
            </Text>
          </View>
        </View>
        <View style={styles.headerActions}>
          <TouchableOpacity
            onPress={clearHistory}
            disabled={clearing || historyLoading || messages.length === 0}
            style={styles.clearButton}
            accessibilityRole="button"
            accessibilityLabel="Clear chat history"
          >
            {clearing
              ? <ActivityIndicator size="small" color={colors.error} />
              : <Text style={[styles.clearText, { color: colors.error, opacity: messages.length ? 1 : 0.45 }]}>Clear</Text>}
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.avatarRing, { borderColor: colors.primary, backgroundColor: colors.surfaceContainerHigh }]}
            onPress={openProfile}
            accessibilityRole="button"
            accessibilityLabel="Open profile"
          >
            <Text style={[styles.avatarText, { color: colors.primaryBright }]}>
              {getUserInitials(user?.display_name ?? 'U')}
            </Text>
          </TouchableOpacity>
        </View>
      </View>

      <ScrollView
        ref={messagesScrollRef}
        contentContainerStyle={[styles.scrollFeed, { paddingBottom: 140 }]}
        showsVerticalScrollIndicator={false}
        onContentSizeChange={() => messagesScrollRef.current?.scrollToEnd({ animated: true })}
      >
        <View style={[styles.bannerCard, { backgroundColor: colors.elevated, borderColor: colors.cardBorder }]}>
          <Text style={[styles.bannerTitle, { color: colors.textPrimary }]}>Ledger-grounded answers</Text>
          <Text style={[styles.bannerDesc, { color: colors.textSecondary }]}>
            Chat responses and the ledger numbers shown below come from your account data.
          </Text>
        </View>

        <View style={styles.suggestionsContainer}>
          <Text style={[styles.suggestionsLabel, { color: colors.textSecondary }]}>QUICK PROMPTS</Text>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chipsScroll}>
            {QUICK_PROMPTS.map((prompt) => (
              <TouchableOpacity
                key={prompt}
                style={[
                  styles.suggestionChip,
                  { backgroundColor: colors.surfaceContainer, borderColor: colors.border, opacity: isTyping ? 0.5 : 1 },
                ]}
                onPress={() => handleSend(prompt)}
                disabled={isTyping}
                activeOpacity={0.7}
              >
                <Text style={[styles.chipText, { color: colors.textPrimary }]}>{prompt}</Text>
              </TouchableOpacity>
            ))}
          </ScrollView>
        </View>

        {historyLoading && messages.length === 0 && (
          <View style={styles.stateRow}>
            <ActivityIndicator color={colors.primary} />
            <Text style={[styles.stateText, { color: colors.textSecondary }]}>Loading saved messages…</Text>
          </View>
        )}
        {historyError && (
          <View style={[styles.errorCard, { backgroundColor: colors.errorContainerBg }]}>
            <Text style={[styles.errorText, { color: colors.error }]}>{historyError}</Text>
            <TouchableOpacity onPress={() => void loadHistory()} disabled={historyLoading}>
              <Text style={[styles.retryText, { color: colors.error }]}>Retry history</Text>
            </TouchableOpacity>
          </View>
        )}
        {!historyLoading && !historyError && messages.length === 0 && (
          <Text style={[styles.emptyText, { color: colors.textSecondary }]}>
            No saved messages yet. Choose a prompt or ask FinAI a question.
          </Text>
        )}

        {messages.map((message) => {
          const isUser = message.role === 'user';
          const metrics = !isUser && message.grounded_metrics !== undefined
            ? getGroundedEntries(message.grounded_metrics)
            : [];
          const isExpanded = Boolean(expandedMetrics[message.id]);
          const visibleMetrics = isExpanded ? metrics : metrics.slice(0, 4);
          const intent = !isUser ? formatIntent(message.intent) : null;
          const synthesisMode = !isUser ? getSynthesisMode(message.grounded_metrics) : null;

          return (
            <View key={message.id} style={[styles.messageRow, isUser ? styles.messageRowUser : styles.messageRowAssistant]}>
              {!isUser && (
                <View style={[styles.assistantAvatar, { backgroundColor: colors.secondaryContainerBg }]}>
                  <Text style={{ color: colors.accentLavender, fontSize: 14 }}>✦</Text>
                </View>
              )}
              <View style={[styles.bubbleWrapper, isUser && styles.userBubbleWrapper]}>
                {!isUser && (
                  <View style={styles.messageBadges}>
                    {intent && (
                      <View style={[styles.intentBadge, { backgroundColor: colors.secondaryContainerBg }]}>
                        <Text style={[styles.intentText, { color: colors.accentLavender }]}>{intent}</Text>
                      </View>
                    )}
                    <View style={[styles.synthesisBadge, { backgroundColor: colors.surfaceContainerHigh }]}>
                      <Text style={[styles.synthesisText, { color: colors.textSecondary }]}>
                        {synthesisMode === 'gemini_grounded' ? 'GEMINI GROUNDED' : 'LEDGER GROUNDED'}
                      </Text>
                    </View>
                    <View
                      style={[
                        styles.synthesisBadge,
                        {
                          backgroundColor:
                            message.audited === false
                              ? colors.errorContainerBg
                              : colors.successContainerBg,
                        },
                      ]}
                    >
                      <Text
                        style={[
                          styles.synthesisText,
                          { color: message.audited === false ? colors.error : colors.primary },
                        ]}
                      >
                        {message.audited === false ? 'AUDIT FALLBACK' : 'POST-AUDITED'}
                      </Text>
                    </View>
                    {message.tools_used?.map((tool) => (
                      <View
                        key={tool}
                        style={[styles.synthesisBadge, { backgroundColor: colors.secondaryContainerBg }]}
                      >
                        <Text style={[styles.synthesisText, { color: colors.accentLavender }]}>
                          {tool.replace(/_/g, ' ').toUpperCase()}
                        </Text>
                      </View>
                    ))}
                  </View>
                )}
                <View
                  style={[
                    styles.bubble,
                    isUser
                      ? [styles.userBubble, { backgroundColor: colors.primary }]
                      : [styles.assistantBubble, { backgroundColor: colors.surface, borderColor: colors.border }],
                  ]}
                >
                  <Text style={[styles.bubbleText, { color: isUser ? '#FFFFFF' : colors.textPrimary }]}>
                    {message.content}
                  </Text>
                </View>

                {!isUser && metrics.length > 0 && (
                  <View style={[styles.groundedCard, { backgroundColor: colors.surface, borderColor: colors.cardBorder }]}>
                    <Text style={[styles.groundedHeading, { color: colors.textSecondary }]}>GROUNDED LEDGER NUMBERS</Text>
                    <View style={styles.metricsWrap}>
                      {visibleMetrics.map((item, index) => (
                        <View key={`${message.id}-${index}`} style={[styles.metricPill, { backgroundColor: colors.surfaceContainer }]}>
                          <Text style={[styles.metricPillLabel, { color: colors.textMuted }]} numberOfLines={1}>
                            {item.label}
                          </Text>
                          <Text style={[styles.metricPillValue, { color: colors.textPrimary }]} numberOfLines={2}>
                            {item.value}
                          </Text>
                        </View>
                      ))}
                    </View>
                    {metrics.length > 4 && (
                      <TouchableOpacity
                        onPress={() => setExpandedMetrics((current) => ({ ...current, [message.id]: !isExpanded }))}
                        activeOpacity={0.7}
                      >
                        <Text style={[styles.expandText, { color: colors.accentLavender }]}>
                          {isExpanded ? 'Show less' : `Show all ${metrics.length} values`}
                        </Text>
                      </TouchableOpacity>
                    )}
                  </View>
                )}
                <Text style={[styles.timestamp, { color: colors.textMuted }]}>{messageTime(message.created_at)}</Text>
              </View>
            </View>
          );
        })}

        {sendError && (
          <View style={[styles.errorCard, { backgroundColor: colors.errorContainerBg }]}>
            <Text style={[styles.errorText, { color: colors.error }]}>{sendError}</Text>
            {retryMessage && (
              <TouchableOpacity
                onPress={() => void submitMessage(retryMessage.query, retryMessage.optimisticId)}
                disabled={isTyping}
              >
                <Text style={[styles.retryText, { color: colors.error }]}>Retry message</Text>
              </TouchableOpacity>
            )}
          </View>
        )}

        {isTyping && (
          <View style={styles.typingIndicatorRow}>
            <View style={[styles.assistantAvatar, { backgroundColor: colors.secondaryContainerBg }]}>
              <Text style={{ color: colors.accentLavender, fontSize: 14 }}>✦</Text>
            </View>
            <View style={[styles.typingBubble, { backgroundColor: colors.surface, borderColor: colors.border }]}>
              <ActivityIndicator size="small" color={colors.accentLavender} />
              <Text style={[styles.typingText, { color: colors.accentLavender }]}>FinAI is responding…</Text>
            </View>
          </View>
        )}
      </ScrollView>

      <Text
        style={[
          styles.disclaimer,
          {
            backgroundColor: colors.surface,
            color: colors.textMuted,
            borderTopColor: colors.border,
          },
        ]}
      >
        Mathematical decision support only — not licensed financial or tax advice.
      </Text>

      <View
        style={[
          styles.inputContainer,
          {
            backgroundColor: colors.surface,
            borderTopColor: colors.border,
            paddingBottom: keyboardVisible ? 10 : Math.max(insets.bottom, 12) + 78,
          },
        ]}
      >
        <TextInput
          style={[styles.inputField, { backgroundColor: colors.inputBg, borderColor: colors.border, color: colors.textPrimary }]}
          placeholder="Ask about your cash flow, goals, or spending…"
          placeholderTextColor={colors.textMuted}
          value={inputText}
          onChangeText={setInputText}
          onSubmitEditing={() => handleSend()}
          returnKeyType="send"
          editable={!isTyping}
        />
        <TouchableOpacity
          style={[
            styles.sendButton,
            { backgroundColor: inputText.trim() && !isTyping ? colors.primary : colors.surfaceContainerHigh },
          ]}
          onPress={() => handleSend()}
          disabled={!inputText.trim() || isTyping}
          activeOpacity={0.8}
        >
          <Text style={[styles.sendIcon, { color: inputText.trim() && !isTyping ? '#FFFFFF' : colors.textMuted }]}>↑</Text>
        </TouchableOpacity>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  header: {
    minHeight: 64, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
    paddingHorizontal: Spacing.margin, paddingVertical: 9, borderBottomWidth: 1,
  },
  headerLeft: { flexDirection: 'row', alignItems: 'center', gap: 10, flex: 1 },
  headerActions: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  aiBadge: { width: 36, height: 36, borderRadius: Radii.md, alignItems: 'center', justifyContent: 'center' },
  aiBadgeIcon: { fontSize: 21 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 7, flexWrap: 'wrap' },
  title: { ...Typography.headlineSm, fontWeight: '700' },
  modelPill: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 7, paddingVertical: 3, borderRadius: Radii.full, gap: 4 },
  pulseDot: { width: 5, height: 5, borderRadius: 3 },
  modelPillText: { ...Typography.labelCaps, fontSize: 9 },
  subtitle: { ...Typography.bodySm, fontSize: 11, marginTop: 2 },
  clearButton: { minWidth: 48, minHeight: 40, alignItems: 'flex-end', justifyContent: 'center', marginLeft: 8 },
  clearText: { ...Typography.labelSm, fontWeight: '700' },
  avatarRing: { width: 32, height: 32, borderWidth: 1.5, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
  avatarText: { ...Typography.labelSm, fontWeight: '700' },
  scrollFeed: { paddingHorizontal: Spacing.margin, paddingTop: Spacing.md, gap: 14 },
  bannerCard: { padding: Spacing.md, borderRadius: Radii.lg, borderWidth: 1, gap: 5 },
  bannerTitle: { ...Typography.labelMd, fontWeight: '700' },
  bannerDesc: { ...Typography.bodySm, lineHeight: 18 },
  suggestionsContainer: { gap: 8 },
  suggestionsLabel: { ...Typography.labelCaps, fontSize: 10, letterSpacing: 0.8 },
  chipsScroll: { gap: 8 },
  suggestionChip: { maxWidth: 300, paddingHorizontal: 12, paddingVertical: 8, borderRadius: Radii.full, borderWidth: 1 },
  chipText: { ...Typography.labelSm, fontWeight: '600' },
  stateRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, padding: 18 },
  stateText: { ...Typography.bodySm },
  emptyText: { ...Typography.bodySm, textAlign: 'center', lineHeight: 20, paddingVertical: 14 },
  errorCard: { borderRadius: Radii.md, padding: 12, gap: 8 },
  errorText: { ...Typography.bodySm, lineHeight: 18 },
  retryText: { ...Typography.labelSm, fontWeight: '700' },
  messageRow: { flexDirection: 'row', gap: 9, marginVertical: 2 },
  messageRowAssistant: { justifyContent: 'flex-start' },
  messageRowUser: { justifyContent: 'flex-end' },
  assistantAvatar: { width: 28, height: 28, borderRadius: 14, alignItems: 'center', justifyContent: 'center', marginTop: 3 },
  bubbleWrapper: { maxWidth: '84%', gap: 5 },
  userBubbleWrapper: { alignItems: 'flex-end' },
  messageBadges: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  intentBadge: { alignSelf: 'flex-start', borderRadius: Radii.full, paddingHorizontal: 8, paddingVertical: 3 },
  intentText: { ...Typography.labelCaps, fontSize: 9 },
  synthesisBadge: { borderRadius: Radii.full, paddingHorizontal: 8, paddingVertical: 3 },
  synthesisText: { ...Typography.labelCaps, fontSize: 8 },
  bubble: { paddingHorizontal: 13, paddingVertical: 10, borderRadius: Radii.lg },
  userBubble: { borderBottomRightRadius: Radii.xs },
  assistantBubble: { borderBottomLeftRadius: Radii.xs, borderWidth: 1 },
  bubbleText: { ...Typography.bodyMd, lineHeight: 21 },
  groundedCard: { marginTop: 3, borderWidth: 1, borderRadius: Radii.md, padding: 10, gap: 8 },
  groundedHeading: { ...Typography.labelCaps, fontSize: 9 },
  metricsWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  metricPill: { maxWidth: '100%', minWidth: 100, borderRadius: Radii.sm, paddingHorizontal: 8, paddingVertical: 6, gap: 3 },
  metricPillLabel: { ...Typography.labelCaps, fontSize: 8, textTransform: 'capitalize' },
  metricPillValue: { ...Typography.labelSm, fontWeight: '700' },
  expandText: { ...Typography.labelSm, fontWeight: '700' },
  timestamp: { ...Typography.labelCaps, fontSize: 9, paddingHorizontal: 4 },
  typingIndicatorRow: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  typingBubble: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 12, paddingVertical: 9, borderRadius: Radii.full, borderWidth: 1 },
  typingText: { ...Typography.labelSm, fontStyle: 'italic' },
  disclaimer: {
    ...Typography.labelCaps,
    fontSize: 9,
    textAlign: 'center',
    paddingHorizontal: Spacing.margin,
    paddingVertical: 5,
    borderTopWidth: 1,
  },
  inputContainer: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: Spacing.margin, paddingTop: 10, borderTopWidth: 1, gap: 9 },
  inputField: { flex: 1, height: 44, borderRadius: Radii.full, borderWidth: 1, paddingHorizontal: 15, ...Typography.bodyMd },
  sendButton: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  sendIcon: { fontSize: 20, fontWeight: '700' },
});
