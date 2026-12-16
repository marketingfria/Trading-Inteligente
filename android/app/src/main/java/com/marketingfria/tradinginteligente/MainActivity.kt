package com.marketingfria.tradinginteligente

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import com.chaquo.python.Python
import org.json.JSONObject
import java.util.UUID
import java.math.BigDecimal
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private companion object {
        const val CREATE_BACKUP_REQUEST = 7101
        const val RESTORE_BACKUP_REQUEST = 7102
        // Work belongs to the Android process, not to an Activity instance.
        // Recreating the screen must not interrupt an in-flight local PAPER task.
        private val worker = Executors.newSingleThreadExecutor()
        @Volatile
        private var localTaskRecoveryChecked = false
        private val localTaskRecoveryLock = Any()
    }

    private lateinit var content: LinearLayout
    private lateinit var engineValue: TextView
    private lateinit var diagnosticValue: TextView
    private lateinit var diagnosticButton: Button
    private lateinit var walletValue: TextView
    private lateinit var marketValue: TextView
    private lateinit var analysisValue: TextView
    private lateinit var technicalValue: TextView
    private lateinit var multiTimeframeValue: TextView
    private lateinit var sessionVwapValue: TextView
    private lateinit var ordersValue: TextView
    private lateinit var marketRulesValue: TextView
    private lateinit var costPolicyValue: TextView
    private lateinit var riskPolicyValue: TextView
    private lateinit var messageValue: TextView
    private lateinit var refreshButton: Button
    private lateinit var copyDashboardButton: Button
    private lateinit var backupButton: Button
    private lateinit var restoreButton: Button
    private var pendingBackupPassword: String? = null
    private var pendingRestorePassword: String? = null
    private lateinit var walletButton: Button
    private lateinit var marketButton: Button
    private lateinit var marketRulesButton: Button
    private lateinit var marketRulesValidationButton: Button
    private lateinit var marketRulesApprovalButton: Button
    private var latestMarketRuleId: String? = null
    private lateinit var costPolicyButton: Button
    private lateinit var costPolicyApprovalButton: Button
    private var latestCostPolicyId: String? = null
    private lateinit var technicalButton: Button
    private lateinit var multiTimeframeButton: Button
    private lateinit var sessionVwapButton: Button
    private lateinit var orderButton: Button
    private lateinit var cancelOrderButton: Button
    private var dashboardAvailable = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildDashboard()
        refreshDashboard()
    }

    private fun buildDashboard() {
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 28, 24, 24)
        }
        content.addView(TextView(this).apply {
            text = "TRADING INTELIGENTE"
            textSize = 23f
            setTextColor(0xFF14243A.toInt())
            setPadding(0, 0, 0, 4)
        })
        content.addView(TextView(this).apply {
            text = "Panel principal · Simulación PAPER"
            textSize = 14f
            setTextColor(0xFF536579.toInt())
            setPadding(0, 0, 0, 20)
        })

        engineValue = addSection("MOTOR", "Consultando estado…")
        diagnosticValue = addSection("DIAGNÓSTICO DEL MOTOR PYTHON", "Prueba no ejecutada en esta sesión.")
        diagnosticButton = Button(this).apply {
            text = "Comprobar motor Python y persistencia"
            setOnClickListener { runAndroidDiagnostics() }
        }
        content.addView(diagnosticButton)

        backupButton = Button(this).apply {
            text = "Crear copia de seguridad local"
            setOnClickListener { requestBackupDestination() }
        }
        content.addView(backupButton)

        restoreButton = Button(this).apply {
            text = "Restaurar copia de seguridad"
            setOnClickListener { requestBackupSource() }
        }
        content.addView(restoreButton)

        walletValue = addSection("CARTERA VIRTUAL", "Consultando saldo…")
        marketValue = addSection("DATOS DE MERCADO · BTC/USDT", "Sin consulta")
        analysisValue = addSection("VALIDACIÓN DE MERCADO", "Inactivo")
        technicalValue = addSection("INDICADORES TÉCNICOS · BTC/USDT · 1m", "Sin análisis guardado")
        multiTimeframeValue = addSection("ANÁLISIS MULTITEMPORAL · BTC/USDT", "Sin captura coordinada 1m / 5m / 15m / 1h / 4h")
        sessionVwapValue = addSection("VWAP DE SESIÓN UTC · BTC/USDT", "Sin cálculo de sesión")
        ordersValue = addSection("ÓRDENES PAPER LOCALES", "Todavía no hay órdenes")
        marketRulesValue = addSection("REGLAS DE MERCADO · BTC/USDT", "Sin reglas capturadas")
        costPolicyValue = addSection("POLÍTICA DE COSTES · BTC/USDT", "Sin política configurada")
        riskPolicyValue = addSection("POLÍTICA DE RIESGO · PAPER", "Consultando política local…")

        marketButton = Button(this).apply {
            text = "Consultar precio público BTC/USDT"
            setOnClickListener { fetchMarketSnapshot() }
        }
        content.addView(marketButton)

        marketRulesButton = Button(this).apply {
            text = "Actualizar reglas públicas Spot BTC/USDT"
            setOnClickListener { fetchMarketRules() }
        }
        content.addView(marketRulesButton)

        marketRulesValidationButton = Button(this).apply {
            text = "Validar reglas públicas de mercado"
            visibility = View.GONE
            setOnClickListener { validateMarketRules() }
        }
        content.addView(marketRulesValidationButton)

        marketRulesApprovalButton = Button(this).apply {
            text = "Revisar y aprobar reglas de mercado"
            visibility = View.GONE
            setOnClickListener { showMarketRulesApprovalDialog() }
        }
        content.addView(marketRulesApprovalButton)

        costPolicyButton = Button(this).apply {
            text = "Configurar borrador de comisiones y deslizamiento"
            setOnClickListener { showCostPolicyDialog() }
        }
        content.addView(costPolicyButton)

        costPolicyApprovalButton = Button(this).apply {
            text = "Revisar y aprobar política de costes"
            visibility = View.GONE
            setOnClickListener { showCostPolicyApprovalDialog() }
        }
        content.addView(costPolicyApprovalButton)

        technicalButton = Button(this).apply {
            text = "Analizar mercado (500 velas cerradas)"
            setOnClickListener { analyzeMarketHistory() }
        }
        content.addView(technicalButton)

        multiTimeframeButton = Button(this).apply {
            text = "Analizar 1m / 5m / 15m / 1h / 4h coordinados"
            setOnClickListener { analyzeMultiTimeframeMarketHistory() }
        }
        content.addView(multiTimeframeButton)

        sessionVwapButton = Button(this).apply {
            text = "Calcular VWAP de sesión UTC"
            setOnClickListener { calculateSessionVWAP() }
        }
        content.addView(sessionVwapButton)

        orderButton = Button(this).apply {
            text = "Crear intención de orden PAPER"
            setOnClickListener { showCreateOrderDialog() }
        }
        content.addView(orderButton)

        cancelOrderButton = Button(this).apply {
            text = "Cancelar orden pendiente"
            setOnClickListener { cancelFirstPendingOrder() }
        }
        content.addView(cancelOrderButton)

        messageValue = TextView(this).apply {
            textSize = 13f
            setTextColor(0xFF536579.toInt())
            setPadding(4, 12, 4, 16)
        }
        content.addView(messageValue)

        walletButton = Button(this).apply {
            text = "Crear cartera PAPER"
            setOnClickListener { showCreateWalletDialog() }
        }
        content.addView(walletButton)

        refreshButton = Button(this).apply {
            text = "Actualizar panel"
            setOnClickListener { refreshDashboard() }
        }
        content.addView(refreshButton)

        copyDashboardButton = Button(this).apply {
            text = "Copiar datos visibles"
            setOnClickListener { copyDashboardData() }
        }
        content.addView(copyDashboardButton)

        content.addView(TextView(this).apply {
            text = "La consulta de mercado es pública y puntual. No mantiene conexión en segundo plano, no usa credenciales privadas y no realiza operaciones."
            textSize = 12f
            setTextColor(0xFF68788A.toInt())
            setPadding(4, 20, 4, 8)
        })
        setContentView(ScrollView(this).apply {
            isFillViewport = true
            addView(content)
        })
    }

    private fun addSection(title: String, initial: String): TextView {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(18, 14, 18, 14)
            setBackgroundColor(0xFFF1F5F9.toInt())
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = 12 }
        }
        card.addView(TextView(this).apply {
            text = title
            textSize = 12f
            setTextColor(0xFF536579.toInt())
        })
        val value = TextView(this).apply {
            text = initial
            textSize = 19f
            setTextColor(0xFF14243A.toInt())
            setPadding(0, 6, 0, 0)
        }
        card.addView(value)
        content.addView(card)
        return value
    }

    private fun copyDashboardData() {
        val report = buildString {
            append("TRADING INTELIGENTE — PANEL PAPER\n")
            append("Estado del snapshot: ")
                .append(if (dashboardAvailable) "DISPONIBLE" else "NO VERIFICADO")
                .append("\n\n")
            val sections = listOf(
                "MOTOR" to engineValue.text,
                "DIAGNÓSTICO DEL MOTOR PYTHON" to diagnosticValue.text,
                "CARTERA VIRTUAL" to walletValue.text,
                "DATOS DE MERCADO · BTC/USDT" to marketValue.text,
                "VALIDACIÓN DE MERCADO" to analysisValue.text,
                "INDICADORES TÉCNICOS · BTC/USDT · 1m" to technicalValue.text,
                "ANÁLISIS MULTITEMPORAL · BTC/USDT" to multiTimeframeValue.text,
                "VWAP DE SESIÓN UTC · BTC/USDT" to sessionVwapValue.text,
                "ÓRDENES PAPER LOCALES" to ordersValue.text,
                "REGLAS DE MERCADO · BTC/USDT" to marketRulesValue.text,
                "POLÍTICA DE COSTES · BTC/USDT" to costPolicyValue.text,
                "POLÍTICA DE RIESGO · PAPER" to riskPolicyValue.text,
                "ÚLTIMO MENSAJE / RESULTADO" to messageValue.text
            )
            sections.forEachIndexed { index, (title, value) ->
                if (index > 0) append("\n")
                append(title).append("\n")
                append(value).append("\n")
            }
        }
        runCatching {
            val clipboard = getSystemService(CLIPBOARD_SERVICE) as ClipboardManager
            clipboard.setPrimaryClip(
                ClipData.newPlainText("Trading Inteligente — datos del panel", report)
            )
        }.onSuccess {
            Toast.makeText(this, "Datos del panel copiados", Toast.LENGTH_SHORT).show()
        }.onFailure {
            Toast.makeText(this, "No se pudieron copiar los datos", Toast.LENGTH_LONG).show()
        }
    }

    private fun runAndroidDiagnostics() {
        setBusy(true)
        diagnosticValue.text = "Ejecutando pruebas locales de Python, contratos, SQLite y seguridad…"
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("android_smoke")
                JSONObject(module.callAttr("run_probe", filesDir.absolutePath).toString())
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { report ->
                    val checks = listOf(
                        "Python" to report.optString("python", "UNKNOWN"),
                        "Contratos de dominio" to report.optString("domain_contracts", "NOT_TESTED"),
                        "SQLAlchemy + SQLite" to report.optString("sqlalchemy_sqlite", "NOT_TESTED"),
                        "SQLite PAPER" to report.optString("paper_database", "NOT_TESTED"),
                        "Persistencia entre procesos" to report.optString("paper_database_process_persistence", "NOT_TESTED"),
                        "Precisión Decimal" to report.optString("decimal_persistence", "NOT_TESTED"),
                        "Ed25519" to report.optString("ed25519", "NOT_TESTED"),
                        "Claves confiables" to report.optString("trusted_keys", "NOT_TESTED"),
                        "Anti-repetición" to report.optString("replay_protection", "NOT_TESTED"),
                        "Almacén de evidencias de estrategias" to report.optString("selection_evidence_store", "NOT_TESTED"),
                        "Persistencia tras reinicio" to report.optString("persistence", "NOT_TESTED")
                    )
                    diagnosticValue.text = buildString {
                        append(if (report.optBoolean("ok")) "PRUEBA SUPERADA" else "PRUEBA CON FALLOS")
                        checks.forEach { (name, value) ->
                            append("\n").append(name).append(": ").append(value)
                        }
                        append("\n").append(report.optString("message"))
                    }
                    messageValue.text = report.optString("message")
                    Toast.makeText(this, if (report.optBoolean("ok")) "Diagnóstico completado" else "El diagnóstico detectó un fallo", Toast.LENGTH_LONG).show()
                }.onFailure { error ->
                    diagnosticValue.text = "No se pudo ejecutar el diagnóstico: ${error.javaClass.simpleName}"
                    messageValue.text = error.message ?: "No se pudo cargar el módulo de diagnóstico Python."
                    Toast.makeText(this, "Diagnóstico Python no disponible", Toast.LENGTH_LONG).show()
                }
                setBusy(false)
            }
        }
    }

    private fun refreshDashboard() {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                module.callAttr("prepare_local_database", filesDir.absolutePath)
                synchronized(localTaskRecoveryLock) {
                    if (!localTaskRecoveryChecked) {
                        module.callAttr("recover_interrupted_local_tasks", filesDir.absolutePath)
                        localTaskRecoveryChecked = true
                    }
                }
                readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { renderDashboard(it) }
                    .onFailure { error ->
                        handleDashboardSnapshotFailure(error)
                        if (error !is DashboardSnapshotUnavailableException) {
                            messageValue.text = error.message ?: "No se pudo actualizar el panel."
                        }
                        Toast.makeText(this, "Estado local no disponible; no se usarán datos anteriores", Toast.LENGTH_LONG).show()
                    }
                setBusy(false)
            }
        }
    }


    private class DashboardSnapshotUnavailableException(cause: Exception) :
        RuntimeException(cause.message ?: "No se pudo validar el snapshot local.", cause)

    private fun readDashboardSnapshot(read: () -> JSONObject): JSONObject {
        return try {
            read()
        } catch (error: Exception) {
            throw DashboardSnapshotUnavailableException(error)
        }
    }

    private fun handleDashboardSnapshotFailure(error: Throwable) {
        if (error is DashboardSnapshotUnavailableException) {
            showDashboardUnavailable(error.cause ?: error)
        }
    }

    private fun showDashboardUnavailable(error: Throwable) {
        dashboardAvailable = false
        engineValue.text = "NO DISPONIBLE · estado del motor sin verificar"
        walletValue.text = "NO DISPONIBLE · cartera sin verificar"
        marketValue.text = "NO DISPONIBLE · cotización/feed sin verificar"
        analysisValue.text = "BLOQUEADO · snapshot local no validado"
        technicalValue.text = "NO DISPONIBLE · análisis sin verificar"
        multiTimeframeValue.text = "NO DISPONIBLE · captura multitemporal sin verificar"
        sessionVwapValue.text = "NO DISPONIBLE · VWAP sin verificar"
        ordersValue.text = "NO DISPONIBLE · órdenes sin verificar"
        marketRulesValue.text = "NO DISPONIBLE · reglas sin verificar"
        costPolicyValue.text = "NO DISPONIBLE · costes sin verificar"
        riskPolicyValue.text = "NO DISPONIBLE · riesgo sin verificar"
        latestMarketRuleId = null
        latestCostPolicyId = null
        marketRulesValidationButton.visibility = View.GONE
        marketRulesApprovalButton.visibility = View.GONE
        costPolicyApprovalButton.visibility = View.GONE
        cancelOrderButton.isEnabled = false
        messageValue.text = "El snapshot SQLite fue rechazado o no pudo leerse. No se muestran datos anteriores como si fueran actuales. Motivo: ${error.message ?: error.javaClass.simpleName}. Puedes volver a actualizar el panel."
    }

    private fun renderDashboard(data: JSONObject) {
        dashboardAvailable = true
        engineValue.text = "${data.optString("mode")} · ${data.optString("engine_status")}"
        val wallet = data.optJSONObject("wallet") ?: JSONObject()
        if (wallet.optString("status") == "READY") {
            walletValue.text = "${wallet.optString("balance")} ${wallet.optString("currency")}"
            walletButton.visibility = View.GONE
        } else {
            walletValue.text = "Todavía no creada"
            walletButton.visibility = View.VISIBLE
        }
        renderMarket(data.optJSONObject("market_data") ?: JSONObject())
        val analysis = data.optJSONObject("analysis") ?: JSONObject()
        analysisValue.text = when (analysis.optString("status", "BLOCKED")) {
            "DATA_READY" -> "Datos válidos · estrategia todavía no activada"
            else -> "Bloqueado · " + analysis.optString("message", "datos no disponibles")
        }
        renderTechnicalAnalysis(data.optJSONObject("technical_analysis"))
        renderMultiTimeframeAnalysis(
            data.optJSONObject("multitimeframe_analysis"),
            data.optJSONObject("multitimeframe_coordination")
        )
        renderSessionVWAP(data.optJSONObject("session_vwap"))
        renderMarketRules(data.optJSONObject("market_rules"))
        renderCostPolicy(data.optJSONObject("cost_policy"))
        renderRiskPolicy(data.optJSONObject("risk_policy"))
        renderPaperOrders(data.optJSONArray("paper_orders"))
        messageValue.text = data.optString("message")
    }

    private fun fetchMarketSnapshot() {
        setBusy(true)
        marketValue.text = "Consultando Binance público…"
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(module.callAttr("fetch_and_store_market_ticker", filesDir.absolutePath, "BTCUSDT").toString())
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") == "ERROR") {
                        Toast.makeText(this, "No hay una cotización nueva válida", Toast.LENGTH_SHORT).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        marketValue.text = "No se pudo consultar el mercado"
                        messageValue.text = error.message ?: "No se pudo consultar el mercado."
                    }
                    Toast.makeText(this, "Consulta de mercado no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun fetchMarketRules() {
        setBusy(true)
        marketRulesValue.text = "Consultando filtros públicos de Binance Spot…"
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "fetch_and_store_public_market_rules",
                        filesDir.absolutePath,
                        "BTCUSDT"
                    ).toString()
                )
                val dashboard = readDashboardSnapshot {
                    JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString())
                }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "SAVED") {
                        Toast.makeText(this, "No se actualizaron las reglas; se conserva la última versión", Toast.LENGTH_LONG).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        marketRulesValue.text = "No se pudieron consultar las reglas."
                        messageValue.text = error.message ?: "Consulta de reglas no disponible."
                    }
                    Toast.makeText(this, "Reglas de mercado no disponibles", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun renderMarketRules(rule: JSONObject?) {
        if (rule == null) {
            latestMarketRuleId = null
            marketRulesValidationButton.visibility = View.GONE
            marketRulesApprovalButton.visibility = View.GONE
            marketRulesValue.text = "Sin reglas guardadas. Pulsa Actualizar reglas públicas Spot."
            return
        }
        latestMarketRuleId = rule.optString("rule_id").takeIf { it.isNotBlank() }
        val ruleStatus = rule.optString("status")
        val validationStatus = rule.optString("validation_status")
        marketRulesValidationButton.visibility =
            if (ruleStatus == "DRAFT" && validationStatus == "PENDING" && latestMarketRuleId != null) View.VISIBLE else View.GONE
        marketRulesApprovalButton.visibility =
            if (ruleStatus == "DRAFT" && validationStatus == "VALIDATED" && latestMarketRuleId != null) View.VISIBLE else View.GONE
        marketRulesValue.text = buildString {
            append(rule.optString("symbol")).append(" · versión ").append(rule.optInt("version"))
            append("\nEstado: ").append(rule.optString("status"))
            append(" / ").append(rule.optString("validation_status"))
            append("\nTick size: ").append(rule.optString("tick_size"))
            append("\nStep size: ").append(rule.optString("step_size"))
            append("\nCantidad mínima: ").append(rule.optString("min_quantity"))
            append("\nCantidad máxima: ").append(rule.optString("max_quantity"))
            append("\nNotional mínimo: ").append(rule.optString("min_notional")).append(" USDT")
            append("\nPrecio mínimo/máximo: ").append(rule.optString("min_price"))
            append(" / ").append(rule.optString("max_price"))
            append("\nFuente: ").append(rule.optString("provider"))
            append("\nCapturadas: ").append(rule.optString("captured_at"))
            if (ruleStatus == "APPROVED") {
                append("\nAprobada por: ").append(rule.optString("approved_by"))
                append("\nMotivo: ").append(rule.optString("approval_reason"))
                append("\nAprobación solo para PAPER; no autoriza reservas ni ejecución.")
            } else {
                append("\nPendiente de revisión humana; no autoriza reservas ni ejecución.")
            }
        }
    }

    private fun validateMarketRules() {
        val ruleId = latestMarketRuleId
        if (ruleId == null) {
            Toast.makeText(this, "No hay una versión de reglas para validar", Toast.LENGTH_SHORT).show()
            return
        }
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr("validate_paper_market_rules", filesDir.absolutePath, ruleId).toString()
                )
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "VALIDATED") {
                        Toast.makeText(this, "Las reglas no superaron la validación", Toast.LENGTH_LONG).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudieron validar las reglas."
                    }
                    Toast.makeText(this, "Validación no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun showMarketRulesApprovalDialog() {
        val ruleId = latestMarketRuleId
        if (ruleId == null) {
            Toast.makeText(this, "No hay reglas validadas para aprobar", Toast.LENGTH_SHORT).show()
            return
        }
        val actor = EditText(this).apply {
            hint = "Responsable de la aprobación"
            setSingleLine(true)
        }
        val reason = EditText(this).apply {
            hint = "Motivo: qué filtros revisaste"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 8, 24, 0)
            addView(TextView(this@MainActivity).apply {
                text = "La aprobación queda registrada localmente y no se puede editar. Comprueba símbolo, tick size, step size, cantidades y notional. Solo prepara reglas para PAPER; no activa reservas ni operaciones."
                textSize = 14f
            })
            addView(actor)
            addView(reason)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("Confirmar aprobación de reglas")
            .setView(container)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Aprobar reglas", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val approvedBy = actor.text.toString().trim()
                val approvalReason = reason.text.toString().trim()
                if (approvedBy.isBlank() || approvalReason.isBlank()) {
                    Toast.makeText(this, "Responsable y motivo son obligatorios", Toast.LENGTH_LONG).show()
                    return@setOnClickListener
                }
                dialog.dismiss()
                approveMarketRules(ruleId, approvedBy, approvalReason)
            }
        }
        dialog.show()
    }

    private fun approveMarketRules(ruleId: String, approvedBy: String, reason: String) {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "approve_paper_market_rules",
                        filesDir.absolutePath,
                        ruleId,
                        approvedBy,
                        reason
                    ).toString()
                )
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "APPROVED") {
                        Toast.makeText(this, "No se aprobaron las reglas", Toast.LENGTH_LONG).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudieron aprobar las reglas."
                    }
                    Toast.makeText(this, "Aprobación no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun showCostPolicyDialog() {
        val fee = EditText(this).apply {
            hint = "Comisión (%) según tu tarifa real"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
            setSingleLine(true)
        }
        val slippage = EditText(this).apply {
            hint = "Margen de deslizamiento (%) que deseas simular"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
            setSingleLine(true)
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 8, 24, 0)
            addView(TextView(this@MainActivity).apply {
                text = "Introduce los porcentajes reales que quieras usar. No hay valores predeterminados. 0.1 significa 0.1%, no 10%. Se guardará un BORRADOR, sin aprobación ni reservas."
                textSize = 14f
            })
            addView(fee)
            addView(slippage)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("Borrador de política de costes")
            .setView(container)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Guardar borrador", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                try {
                    if (fee.text.isNullOrBlank() || slippage.text.isNullOrBlank()) {
                        Toast.makeText(this, "Completa ambos porcentajes", Toast.LENGTH_SHORT).show()
                        return@setOnClickListener
                    }
                    val feePercent = BigDecimal(fee.text.toString().trim())
                    val slippagePercent = BigDecimal(slippage.text.toString().trim())
                    if (feePercent < BigDecimal.ZERO || feePercent >= BigDecimal("100") ||
                        slippagePercent < BigDecimal.ZERO || slippagePercent >= BigDecimal("100")) {
                        Toast.makeText(this, "Cada porcentaje debe ser >= 0 y < 100", Toast.LENGTH_LONG).show()
                        return@setOnClickListener
                    }
                    val feeRate = feePercent.divide(BigDecimal("100")).toPlainString()
                    val slippageRate = slippagePercent.divide(BigDecimal("100")).toPlainString()
                    dialog.dismiss()
                    createCostPolicyDraft(feeRate, slippageRate)
                } catch (_: NumberFormatException) {
                    Toast.makeText(this, "Introduce porcentajes numéricos usando punto decimal", Toast.LENGTH_LONG).show()
                }
            }
        }
        dialog.show()
    }

    private fun createCostPolicyDraft(feeRate: String, slippageRate: String) {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "create_paper_cost_policy_draft",
                        filesDir.absolutePath,
                        "BTCUSDT",
                        feeRate,
                        slippageRate
                    ).toString()
                )
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "DRAFT") {
                        Toast.makeText(this, "No se guardó el borrador", Toast.LENGTH_LONG).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudo guardar la política de costes."
                    }
                    Toast.makeText(this, "Política no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun renderCostPolicy(policy: JSONObject?) {
        if (policy == null) {
            latestCostPolicyId = null
            costPolicyApprovalButton.visibility = View.GONE
            costPolicyValue.text = "Sin política. Introduce tus porcentajes reales para crear un borrador."
            return
        }
        latestCostPolicyId = policy.optString("policy_id").takeIf { it.isNotBlank() }
        costPolicyApprovalButton.visibility =
            if (policy.optString("status") == "DRAFT" && latestCostPolicyId != null) View.VISIBLE else View.GONE
        val feePercent = runCatching { BigDecimal(policy.optString("fee_rate")).multiply(BigDecimal("100")).stripTrailingZeros().toPlainString() }.getOrDefault("—")
        val slippagePercent = runCatching { BigDecimal(policy.optString("slippage_buffer_rate")).multiply(BigDecimal("100")).stripTrailingZeros().toPlainString() }.getOrDefault("—")
        costPolicyValue.text = buildString {
            append(policy.optString("symbol")).append(" · versión ").append(policy.optInt("version"))
            append("\nEstado: ").append(policy.optString("status"))
            append("\nComisión: ").append(feePercent).append("%")
            append("\nDeslizamiento: ").append(slippagePercent).append("%")
            append("\nCreada: ").append(policy.optString("created_at"))
            append("\nAún no aprobada: no autoriza reservas ni ejecución.")
        }
    }

    private fun renderRiskPolicy(snapshot: JSONObject?) {
        val risk = snapshot ?: JSONObject()
        val latest = risk.optJSONObject("latest")
        val approved = risk.optJSONObject("approved")
        if (latest == null) {
            riskPolicyValue.text = "No configurada. No se han definido límites de riesgo."
            return
        }
        riskPolicyValue.text = buildString {
            append("Versión ").append(latest.optInt("version"))
            append("\nEstado: ").append(latest.optString("status"))
            append(" / ").append(latest.optString("validation_status"))
            append("\nRiesgo máximo por operación: ").append(latest.optString("max_risk_per_trade_percent")).append("%")
            append("\nExposición máxima: ").append(latest.optString("max_open_exposure_percent")).append("%")
            append("\nPérdida diaria máxima: ").append(latest.optString("max_daily_loss_percent")).append("%")
            append("\nÓrdenes abiertas máximas: ").append(latest.optInt("max_open_orders"))
            append("\nAntigüedad máxima de cotización: ").append(latest.optInt("max_quote_age_seconds")).append(" s")
            append("\nSpread máximo: ").append(latest.optString("max_spread_bps")).append(" bps")
            append("\nSímbolos: ").append(latest.optString("allowed_symbols_json"))
            append("\nTipos de orden: ").append(latest.optString("allowed_order_types_json"))
            if (approved != null) {
                append("\nAprobada por: ").append(approved.optString("approved_by"))
                append("\nMotivo: ").append(approved.optString("approval_reason"))
            } else {
                append("\nSin política aprobada.")
            }
            append("\nSolo lectura: no autoriza reservas, órdenes ni ejecución.")
        }
    }

    private fun showCostPolicyApprovalDialog() {
        val policyId = latestCostPolicyId
        if (policyId == null) {
            Toast.makeText(this, "No hay un borrador para aprobar", Toast.LENGTH_SHORT).show()
            return
        }
        val actor = EditText(this).apply {
            hint = "Responsable de la aprobación"
            setSingleLine(true)
        }
        val reason = EditText(this).apply {
            hint = "Motivo: cómo verificaste comisión y margen"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 8, 24, 0)
            addView(TextView(this@MainActivity).apply {
                text = "Esta acción registra una aprobación local e inmutable para PAPER. Comprueba antes que la comisión coincide con tu tarifa actual de Binance y que el margen de deslizamiento es una decisión consciente. No activa reservas ni operaciones."
                textSize = 14f
            })
            addView(actor)
            addView(reason)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("Confirmar aprobación de costes")
            .setView(container)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Aprobar política", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val approvedBy = actor.text.toString().trim()
                val approvalReason = reason.text.toString().trim()
                if (approvedBy.isBlank() || approvalReason.isBlank()) {
                    Toast.makeText(this, "Responsable y motivo son obligatorios", Toast.LENGTH_LONG).show()
                    return@setOnClickListener
                }
                dialog.dismiss()
                approveCostPolicy(policyId, approvedBy, approvalReason)
            }
        }
        dialog.show()
    }

    private fun approveCostPolicy(policyId: String, approvedBy: String, reason: String) {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "approve_paper_cost_policy",
                        filesDir.absolutePath,
                        policyId,
                        approvedBy,
                        reason
                    ).toString()
                )
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "APPROVED") {
                        Toast.makeText(this, "No se aprobó la política", Toast.LENGTH_LONG).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudo aprobar la política."
                    }
                    Toast.makeText(this, "Aprobación no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun localTaskRequestId(key: String): String {
        val preferences = getSharedPreferences("local_task_requests", MODE_PRIVATE)
        val existing = preferences.getString(key, null)
        if (!existing.isNullOrBlank()) return existing
        val created = UUID.randomUUID().toString()
        preferences.edit().putString(key, created).commit()
        return created
    }

    private fun clearLocalTaskRequestId(key: String) {
        getSharedPreferences("local_task_requests", MODE_PRIVATE)
            .edit().remove(key).commit()
    }

    private fun analyzeMarketHistory() {
        val requestKey = "technical-analysis-btcusdt-1m"
        val requestId = localTaskRequestId(requestKey)
        setBusy(true)
        technicalValue.text = "Descargando y validando velas públicas…"
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "fetch_and_analyze_market_history",
                        filesDir.absolutePath,
                        "BTCUSDT",
                        "1m",
                        500,
                        requestId
                    ).toString()
                )
                if (response.optString("task_status") in setOf(
                        "COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"
                    )) {
                    clearLocalTaskRequestId(requestKey)
                }
                val dashboard = readDashboardSnapshot {
                    JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString())
                }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "READY") {
                        Toast.makeText(this, "No se pudo actualizar el análisis", Toast.LENGTH_SHORT).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudo analizar el mercado."
                    }
                    Toast.makeText(this, "Análisis no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }


    private fun analyzeMultiTimeframeMarketHistory() {
        val requestKey = "technical-analysis-btcusdt-multitimeframe"
        val requestId = localTaskRequestId(requestKey)
        setBusy(true)
        multiTimeframeValue.text = "Descargando y validando 500 velas cerradas por intervalo…"
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "fetch_and_analyze_market_history_multi_interval",
                        filesDir.absolutePath,
                        "BTCUSDT",
                        500,
                        requestId
                    ).toString()
                )
                if (response.optString("task_status") in setOf(
                        "COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"
                    )) {
                    clearLocalTaskRequestId(requestKey)
                }
                val dashboard = readDashboardSnapshot {
                    JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString())
                }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "READY") {
                        Toast.makeText(this, "Captura multitemporal incompleta; no se guardó un lote parcial", Toast.LENGTH_LONG).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        multiTimeframeValue.text = "No se pudo completar la captura multitemporal."
                        messageValue.text = error.message ?: "Análisis multitemporal no disponible."
                    }
                    Toast.makeText(this, "Análisis multitemporal no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun calculateSessionVWAP() {
        setBusy(true)
        sessionVwapValue.text = "Descargando y validando todas las velas cerradas de la sesión UTC…"
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "fetch_and_store_session_vwap",
                        filesDir.absolutePath,
                        "BTCUSDT"
                    ).toString()
                )
                val dashboard = readDashboardSnapshot {
                    JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString())
                }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = response.optString("message")
                    if (response.optString("status") != "READY") {
                        Toast.makeText(this, "VWAP no actualizado; no se guardó un resultado parcial", Toast.LENGTH_SHORT).show()
                    }
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudo calcular el VWAP de sesión."
                    }
                    Toast.makeText(this, "VWAP de sesión no disponible", Toast.LENGTH_SHORT).show()
                }
                setBusy(false)
            }
        }
    }

    private fun renderMultiTimeframeAnalysis(data: JSONObject?, coordination: JSONObject?) {
        if (data == null) {
            multiTimeframeValue.text = buildString {
                append("Sin captura coordinada guardada. Pulsa Analizar las cinco temporalidades.")
                append("\\n\\nCoordinación descriptiva: BLOQUEADO · se necesita una captura completa y fresca.")
                append("\\nDecisión: WAIT · evaluación de estrategia desactivada · ejecución no autorizada.")
            }
            return
        }
        val intervals = data.optJSONArray("intervals") ?: org.json.JSONArray()
        multiTimeframeValue.text = buildString {
            append("Estado del conjunto: ").append(data.optString("status", "INCOMPLETE"))
            append("\nSímbolo: ").append(data.optString("symbol", "BTCUSDT"))
            if (!data.isNull("capture_id")) {
                append("\nCaptura: ").append(data.optString("capture_id"))
                append("\nHora común del servidor: ").append(data.optString("captured_at"))
            }
            val missing = data.optJSONArray("missing_intervals")
            val stale = data.optJSONArray("stale_intervals")
            val uncorrelated = data.optJSONArray("uncorrelated_intervals")
            if (missing != null && missing.length() > 0) {
                append("\nFaltan: ").append((0 until missing.length()).joinToString { missing.optString(it) })
            }
            if (stale != null && stale.length() > 0) {
                append("\nDesactualizados: ").append((0 until stale.length()).joinToString { stale.optString(it) })
            }
            if (uncorrelated != null && uncorrelated.length() > 0) {
                append("\nSin captura común: ").append((0 until uncorrelated.length()).joinToString { uncorrelated.optString(it) })
            }
            for (index in 0 until intervals.length()) {
                val item = intervals.optJSONObject(index)
                append("\n\n— ").append(item?.optString("interval") ?: listOf("1m", "5m", "15m", "1h", "4h").getOrElse(index) { "Intervalo" }).append(" —")
                if (item == null) {
                    append("\nSin datos guardados.")
                    continue
                }
                val freshness = item.optString("freshness_status", "UNKNOWN")
                append("\nEstado: ").append(freshness)
                append(" · antigüedad: ").append(item.optLong("age_ms")).append(" ms")
                if (freshness == "FRESH") {
                    val indicators = item.optJSONObject("indicators") ?: JSONObject()
                    append("\nÚltimo cierre: ").append(item.optString("last_close")).append(" USDT")
                    append("\nRSI(14): ").append(indicators.optString("rsi_14", "No disponible"))
                    append("\nEMA50 / EMA200: ").append(indicators.optString("ema_50", "Calentando"))
                    append(" / ").append(indicators.optString("ema_200", "Calentando"))
                    append("\nADX(14): ").append(indicators.optString("adx_14", "Calentando"))
                    append("\nEstructura / presión: ").append(indicators.optString("directional_structure", "NO CALCULADA"))
                    append(" / ").append(indicators.optString("directional_pressure", "NO CALCULADA"))
                } else {
                    append("\nAnálisis desactualizado: indicadores ocultos hasta una captura nueva y fresca.")
                }
            }
            append("\n\nLos intervalos se muestran por separado.")
            append("\n\n— Coordinación descriptiva —")
            val coordinated = coordination ?: JSONObject()
            val coordinationStatus = coordinated.optString("status", "BLOCKED")
            append("\nEstado: ").append(coordinationStatus)
            if (coordinationStatus == "ANALYZED") {
                append("\nContexto 4h/1h: ").append(coordinated.optString("context", "UNAVAILABLE"))
                append("\nOportunidad 15m: ").append(coordinated.optString("opportunity_15m", "NOT_ASSESSED"))
                append("\nConfirmación 5m: ").append(coordinated.optString("confirmation_5m", "NOT_ASSESSED"))
                append("\nTiming 1m: ").append(coordinated.optString("timing_1m", "NOT_ASSESSED"))
                append("\nDecisión: WAIT")
            } else {
                append("\nNo se interpreta el mercado hasta disponer de una captura válida.")
            }
            val reasons = coordinated.optJSONArray("reasons")
            if (reasons != null) {
                for (index in 0 until reasons.length()) {
                    append("\n· ").append(reasons.optString(index))
                }
            }
            append("\nEvaluación de estrategia: DESACTIVADA · Ejecución: NO AUTORIZADA")
        }
    }

    private fun renderTechnicalAnalysis(data: JSONObject?) {
        if (data == null) {
            technicalValue.text = "Sin análisis local guardado. Pulsa Analizar mercado."
            return
        }
        val freshness = data.optString("freshness_status", "UNKNOWN")
        technicalValue.text = buildString {
            append("Estado del análisis: ").append(freshness)
            append(" · antigüedad: ").append(data.optLong("age_ms")).append(" ms")
            if (freshness != "FRESH") {
                append("\nAnálisis desactualizado: indicadores ocultos hasta una captura nueva y fresca.")
            } else {
                val indicators = data.optJSONObject("indicators") ?: JSONObject()
                append("\nVelas cerradas: ").append(data.optInt("bar_count"))
                append("\nÚltimo cierre: ").append(data.optString("last_close")).append(" USDT")
                append("\nRSI(14): ").append(indicators.optString("rsi_14"))
                append("\nEMA(12): ").append(indicators.optString("ema_12"))
                append("\nEMA(26): ").append(indicators.optString("ema_26"))
                append("\nEMA(50): ").append(if (indicators.isNull("ema_50")) "Calentando" else indicators.optString("ema_50"))
                append("\nEMA(200): ").append(if (indicators.isNull("ema_200")) "Calentando (requiere 200 velas)" else indicators.optString("ema_200"))
                append("\nATR(14): ").append(indicators.optString("atr_14"))
                append("\nATR porcentual: ").append(if (indicators.isNull("atr_percent")) "No disponible" else indicators.optString("atr_percent") + "%")
                append("\nAmplitud Bollinger: ").append(if (indicators.isNull("bollinger_bandwidth_percent")) "Calentando" else indicators.optString("bollinger_bandwidth_percent") + "%")
                append("\nEstructura EMA: ").append(indicators.optString("directional_structure", "NO CALCULADA"))
                append("\nPresión direccional DI: ").append(indicators.optString("directional_pressure", "NO CALCULADA"))
                append("\nRégimen global: INDETERMINATE (sin calibración)")
                append("\nDI+(14): ").append(if (indicators.isNull("di_plus_14")) "Sin calcular; vuelve a analizar" else indicators.optString("di_plus_14"))
                append("\nDI-(14): ").append(if (indicators.isNull("di_minus_14")) "Sin calcular; vuelve a analizar" else indicators.optString("di_minus_14"))
                append("\nDX(14): ").append(if (indicators.isNull("dx_14")) "Sin calcular; vuelve a analizar" else indicators.optString("dx_14"))
                append("\nADX(14): ").append(if (indicators.isNull("adx_14")) "Sin calcular; vuelve a analizar (requiere 28 velas)" else indicators.optString("adx_14"))
                append("\nBollinger SMA(20): ").append(if (indicators.isNull("bollinger_middle_20")) "Sin calcular; vuelve a analizar" else indicators.optString("bollinger_middle_20"))
                append("\nBollinger superior (20, 2): ").append(if (indicators.isNull("bollinger_upper_20_2")) "Sin calcular; vuelve a analizar" else indicators.optString("bollinger_upper_20_2"))
                append("\nBollinger inferior (20, 2): ").append(if (indicators.isNull("bollinger_lower_20_2")) "Sin calcular; vuelve a analizar" else indicators.optString("bollinger_lower_20_2"))
                append("\nMACD: ").append(indicators.optString("macd_12_26"))
                append("\nSeñal MACD(9): ").append(indicators.optString("macd_signal_9"))
                append("\nHistograma: ").append(indicators.optString("macd_histogram"))
                append("\nVolumen base última vela: ").append(if (indicators.isNull("volume_base_last")) "No disponible" else indicators.optString("volume_base_last"))
                append("\nMedia volumen base 20 velas previas: ").append(if (indicators.isNull("volume_base_sma20_previous")) "Calentando" else indicators.optString("volume_base_sma20_previous"))
                append("\nVolumen relativo (20 previas): ").append(if (indicators.isNull("relative_volume20")) "No disponible" else indicators.optString("relative_volume20"))
                append("\nEstado volumen: ").append(indicators.optString("volume_status", "NO CALCULADO"))
                append("\nRango previo 20 velas: ").append(indicators.optString("range_low20", "—"))
                    .append(" – ").append(indicators.optString("range_high20", "—"))
                append("\nCierre vs rango previo: ").append(indicators.optString("range_position", "NO CALCULADO"))
                append("\nÚltima vela: ").append(data.optString("last_closed_at"))
                append("\nCalculado: ").append(data.optString("calculated_at"))
            }
            append("\nSin señal ni autorización de operaciones.")
        }
    }


    private fun renderSessionVWAP(data: JSONObject?) {
        if (data == null) {
            sessionVwapValue.text = "VWAP no disponible · todavía no hay una sesión calculada."
            return
        }
        val freshness = data.optString("freshness_status", "UNKNOWN")
        val status = data.optString("status", "NOT_AVAILABLE")
        sessionVwapValue.text = buildString {
            append("Estado: ").append(freshness)
            if (status == "READY" && freshness == "FRESH" && !data.isNull("value")) {
                append("\nVWAP: ").append(data.optString("value")).append(" USDT")
            } else {
                append("\nValor no disponible; no se reutiliza un cálculo antiguo.")
            }
            append("\nAnclaje: ").append(data.optString("session_start")).append(" UTC")
            append("\nÚltima vela cerrada: ").append(data.optString("last_candle_close"))
            append("\nVelas: ").append(data.optInt("candle_count"))
                .append(" / ").append(data.optInt("expected_count"))
            if (!data.isNull("base_volume")) {
                append("\nVolumen base acumulado: ").append(data.optString("base_volume"))
            }
            if (!data.isNull("error_code")) {
                append("\nCódigo: ").append(data.optString("error_code"))
            }
            append("\nIndicador informativo; no genera señales ni órdenes.")
        }
    }

    private fun renderMarket(data: JSONObject) {
        val quote = data.optJSONObject("latest_quote")
        val health = data.optJSONObject("feed_health") ?: JSONObject()
        val feedStatus = health.optString("status", "NOT_CONNECTED")
        val quoteStatus = quote?.optString("status", "UNKNOWN") ?: "MISSING"
        marketValue.text = if (quote == null) {
            "Sin cotizaciones guardadas\nEstado del feed: $feedStatus"
        } else {
            buildString {
                if (feedStatus == "FRESH" && quoteStatus == "FRESH") {
                    append("Cotización vigente\n")
                    append("Último: ").append(quote.optString("last")).append(" USDT")
                    append("\nBid: ").append(quote.optString("bid"))
                    append(" · Ask: ").append(quote.optString("ask"))
                } else {
                    append("Última cotización guardada · NO VIGENTE\n")
                    append("No utilizar estos precios para evaluar el mercado.")
                }
                append("\nAntigüedad: ").append(quote.optLong("age_ms")).append(" ms")
                append("\nEvento: ").append(quote.optString("source_event_at"))
                append("\nEstado de cotización: ").append(quoteStatus)
                append("\nEstado del feed: ").append(feedStatus)
                if (!health.isNull("last_error_code")) {
                    append("\nÚltimo error: ").append(health.optString("last_error_code"))
                }
            }
        }
    }

    private fun showCreateWalletDialog() {
        val amountInput = EditText(this).apply {
            hint = "Ejemplo: 1000.00"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
            setSingleLine(true)
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 8, 24, 0)
            addView(TextView(this@MainActivity).apply {
                text = "Define el saldo virtual inicial en USDT. No es un depósito real."
                textSize = 14f
            })
            addView(amountInput)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("Nueva cartera PAPER")
            .setView(container)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Crear", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val amount = amountInput.text.toString().trim()
                if (amount.isEmpty()) {
                    amountInput.error = "Introduce un saldo virtual"
                    return@setOnClickListener
                }
                dialog.dismiss()
                createWallet(amount)
            }
        }
        dialog.show()
    }

    private fun createWallet(amount: String) {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                module.callAttr("create_paper_wallet", filesDir.absolutePath, amount)
                readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess {
                    renderDashboard(it)
                    Toast.makeText(this, "Cartera PAPER creada", Toast.LENGTH_SHORT).show()
                }.onFailure {
                    handleDashboardSnapshotFailure(it)
                    if (it !is DashboardSnapshotUnavailableException) {
                        messageValue.text = it.message ?: "No se pudo crear la cartera."
                    }
                    Toast.makeText(this, "No se pudo crear: ${it.message ?: "importe no válido"}", Toast.LENGTH_LONG).show()
                }
                setBusy(false)
            }
        }
    }


    private fun renderPaperOrders(orders: org.json.JSONArray?) {
        if (orders == null || orders.length() == 0) {
            ordersValue.text = "Todavía no hay órdenes PAPER locales."
            cancelOrderButton.isEnabled = false
            return
        }
        val lines = mutableListOf<String>()
        var hasPending = false
        for (index in 0 until orders.length()) {
            val order = orders.optJSONObject(index) ?: continue
            lines.add(
                "${order.optString("symbol")} · ${order.optString("trade_action")} · " +
                    "${order.optString("quantity")} · ${order.optString("status")} · v${order.optInt("version")}"
            )
            if (order.optString("status") == "AWAITING_PRICE") hasPending = true
        }
        ordersValue.text = lines.joinToString("\n")
        cancelOrderButton.isEnabled = hasPending
    }

    private fun showCreateOrderDialog() {
        val quantity = EditText(this).apply {
            hint = "Cantidad BTC, por ejemplo 0.001"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        }
        val stop = EditText(this).apply {
            hint = "Stop de referencia, por ejemplo 60000"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        }
        val limit = EditText(this).apply {
            hint = "Precio límite, por ejemplo 65000"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 8, 24, 0)
            addView(TextView(this@MainActivity).apply {
                text = "Se guardará una intención BUY/LONG para BTCUSDT. No reserva saldo ni ejecuta operaciones."
                textSize = 14f
            })
            addView(quantity)
            addView(stop)
            addView(limit)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("Nueva orden PAPER LIMIT")
            .setView(container)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Guardar intención", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                if (quantity.text.isNullOrBlank() || stop.text.isNullOrBlank() || limit.text.isNullOrBlank()) {
                    Toast.makeText(this, "Completa cantidad, stop y límite", Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                dialog.dismiss()
                createPaperOrder(quantity.text.toString(), stop.text.toString(), limit.text.toString())
            }
        }
        dialog.show()
    }

    private fun createPaperOrder(quantity: String, stop: String, limit: String) {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val response = JSONObject(
                    module.callAttr(
                        "create_paper_order",
                        filesDir.absolutePath,
                        "BTCUSDT",
                        "LIMIT",
                        quantity,
                        stop,
                        "android-order-create-${UUID.randomUUID()}",
                        limit
                    ).toString()
                )
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, dashboard)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = "Intención PAPER guardada: ${response.optString("status")}. No se ejecutó."
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = "No se pudo guardar la orden: ${error.message ?: error.javaClass.simpleName}"
                    }
                }
                setBusy(false)
            }
        }
    }

    private fun cancelFirstPendingOrder() {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val dashboard = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                val orders = dashboard.optJSONArray("paper_orders") ?: org.json.JSONArray()
                var pendingId: String? = null
                for (index in 0 until orders.length()) {
                    val order = orders.optJSONObject(index) ?: continue
                    if (order.optString("status") == "AWAITING_PRICE") {
                        pendingId = order.optString("order_id")
                        break
                    }
                }
                if (pendingId == null) throw IllegalStateException("No hay órdenes pendientes para cancelar.")
                val response = JSONObject(
                    module.callAttr(
                        "cancel_paper_order",
                        filesDir.absolutePath,
                        pendingId,
                        "android-order-cancel-${UUID.randomUUID()}"
                    ).toString()
                )
                val refreshed = readDashboardSnapshot { JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString()) }
                Pair(response, refreshed)
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (response, dashboard) ->
                    renderDashboard(dashboard)
                    messageValue.text = "Orden cancelada: ${response.optString("status")}."
                }.onFailure { error ->
                    handleDashboardSnapshotFailure(error)
                    if (error !is DashboardSnapshotUnavailableException) {
                        messageValue.text = error.message ?: "No se pudo cancelar la orden."
                    }
                }
                setBusy(false)
            }
        }
    }


    private fun requestBackupDestination() {
        val password = EditText(this).apply {
            hint = "Contraseña (mínimo 12 caracteres)"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val confirmation = EditText(this).apply {
            hint = "Repite la contraseña"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val fields = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 8, 32, 0)
            addView(password)
            addView(confirmation)
            addView(TextView(this@MainActivity).apply {
                text = "Guarda esta contraseña en un lugar seguro. No podremos recuperarla si la olvidas."
                textSize = 13f
            })
        }
        AlertDialog.Builder(this)
            .setTitle("Cifrar copia de seguridad")
            .setView(fields)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Continuar") { _, _ ->
                val first = password.text.toString()
                if (first.length < 12 || first != confirmation.text.toString()) {
                    Toast.makeText(this, "Usa al menos 12 caracteres y confirma la misma contraseña.", Toast.LENGTH_LONG).show()
                } else {
                    pendingBackupPassword = first
                    val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "application/octet-stream"
                        putExtra(Intent.EXTRA_TITLE, "trading-inteligente-paper-backup.tibak")
                    }
                    startActivityForResult(intent, CREATE_BACKUP_REQUEST)
                }
            }
            .show()
    }

    private fun requestBackupSource() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/octet-stream"
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        startActivityForResult(intent, RESTORE_BACKUP_REQUEST)
    }

    @Deprecated("Using the platform document picker for broad Android compatibility")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK) {
            if (requestCode == CREATE_BACKUP_REQUEST) pendingBackupPassword = null
            return
        }
        val uri = data?.data ?: run {
            if (requestCode == CREATE_BACKUP_REQUEST) pendingBackupPassword = null
            return
        }
        when (requestCode) {
            CREATE_BACKUP_REQUEST -> {
                val password = pendingBackupPassword
                pendingBackupPassword = null
                if (password != null) exportBackupTo(uri, password)
            }
            RESTORE_BACKUP_REQUEST -> confirmBackupRestore(uri)
        }
    }

    private fun exportBackupTo(destination: Uri, password: String) {
        setBusy(true)
        worker.execute {
            val result = runCatching {
                val temporary = java.io.File(cacheDir, "trading-inteligente-backup.tibak")
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val report = JSONObject(
                    module.callAttr(
                        "export_local_database_backup",
                        filesDir.absolutePath,
                        temporary.absolutePath,
                        password
                    ).toString()
                )
                contentResolver.openOutputStream(destination, "w")?.use { output ->
                    temporary.inputStream().use { input -> input.copyTo(output) }
                } ?: throw IllegalStateException("No se pudo escribir en el destino seleccionado.")
                temporary.delete()
                report
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { report ->
                    messageValue.text = "Copia cifrada creada y verificada. SHA-256: ${report.optString("backup_sha256")}"
                    Toast.makeText(this, "Copia de seguridad guardada", Toast.LENGTH_LONG).show()
                }.onFailure { error ->
                    messageValue.text = "No se pudo crear la copia: ${error.message ?: error.javaClass.simpleName}"
                    Toast.makeText(this, "Error al crear copia", Toast.LENGTH_LONG).show()
                }
                setBusy(false)
            }
        }
    }

    private fun confirmBackupRestore(source: Uri) {
        val password = EditText(this).apply {
            hint = "Contraseña (dejar vacío para copia antigua sin cifrar)"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        AlertDialog.Builder(this)
            .setTitle("Restaurar copia PAPER")
            .setMessage(
                "La restauración reemplazará los datos locales actuales. Las copias antiguas sin cifrar " +
                    "siguen siendo compatibles; para las copias cifradas introduce su contraseña. " +
                    "Si la olvidas, no podremos recuperar esa copia."
            )
            .setView(password)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Restaurar") { _, _ ->
                pendingRestorePassword = password.text.toString().ifBlank { null }
                restoreBackupFrom(source)
            }
            .show()
    }

    private fun restoreBackupFrom(source: Uri) {
        val password = pendingRestorePassword
        pendingRestorePassword = null
        setBusy(true)
        worker.execute {
            val temporary = java.io.File(cacheDir, "trading-inteligente-restore.tibak")
            val result = runCatching {
                contentResolver.openInputStream(source)?.use { input ->
                    temporary.outputStream().use { output -> input.copyTo(output) }
                } ?: throw IllegalStateException("No se pudo leer el archivo seleccionado.")
                val module = Python.getInstance().getModule("trading_engine.android_app")
                val report = JSONObject(
                    module.callAttr(
                        "restore_local_database_backup",
                        filesDir.absolutePath,
                        temporary.absolutePath,
                        password
                    ).toString()
                )
                val dashboard = runCatching {
                    readDashboardSnapshot {
                        JSONObject(module.callAttr("dashboard_snapshot", filesDir.absolutePath).toString())
                    }
                }.getOrNull()
                Pair(report, dashboard)
            }.also {
                temporary.delete()
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                result.onSuccess { (report, dashboard) ->
                    if (dashboard != null) renderDashboard(dashboard)
                    messageValue.text = "Copia restaurada y validada (esquema ${report.optInt("schema_version")}). Motor PAPER permanece STOPPED."
                    Toast.makeText(this, "Datos locales restaurados", Toast.LENGTH_LONG).show()
                }.onFailure { error ->
                    messageValue.text = "Restauración rechazada o fallida: ${error.message ?: error.javaClass.simpleName}"
                    Toast.makeText(this, "No se pudo restaurar la copia", Toast.LENGTH_LONG).show()
                }
                setBusy(false)
            }
        }
    }

    private fun setBusy(busy: Boolean) {
        refreshButton.isEnabled = !busy
        backupButton.isEnabled = !busy
        restoreButton.isEnabled = !busy
        diagnosticButton.isEnabled = !busy
        walletButton.isEnabled = !busy && dashboardAvailable
        marketButton.isEnabled = !busy && dashboardAvailable
        marketRulesButton.isEnabled = !busy && dashboardAvailable
        marketRulesValidationButton.isEnabled = !busy && dashboardAvailable
        marketRulesApprovalButton.isEnabled = !busy && dashboardAvailable
        costPolicyButton.isEnabled = !busy && dashboardAvailable
        costPolicyApprovalButton.isEnabled = !busy && dashboardAvailable
        technicalButton.isEnabled = !busy && dashboardAvailable
        multiTimeframeButton.isEnabled = !busy && dashboardAvailable
        sessionVwapButton.isEnabled = !busy && dashboardAvailable
        orderButton.isEnabled = !busy && dashboardAvailable
        cancelOrderButton.isEnabled = !busy && dashboardAvailable && cancelOrderButton.isEnabled
    }

}
