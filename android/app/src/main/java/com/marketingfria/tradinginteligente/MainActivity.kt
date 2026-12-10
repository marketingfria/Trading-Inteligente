package com.marketingfria.tradinginteligente

import android.app.Activity
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import com.chaquo.python.Python
import org.json.JSONObject
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private lateinit var statusText: TextView
    private lateinit var testButton: Button
    private val probeExecutor = Executors.newSingleThreadExecutor()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        statusText = TextView(this).apply {
            text = "Trading Inteligente\nModo PAPER · motor detenido"
            textSize = 18f
            gravity = Gravity.CENTER
            setPadding(32, 32, 32, 32)
        }

        testButton = Button(this).apply {
            text = "Comprobar motor Python"
            setOnClickListener { runCompatibilityProbe() }
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(24, 24, 24, 24)
            addView(statusText)
            addView(testButton)
        }
        setContentView(layout)
    }

    private fun runCompatibilityProbe() {
        testButton.isEnabled = false
        statusText.text = "Comprobando Python, contratos, Ed25519 y SQLite…"

        probeExecutor.execute {
            val output = try {
                val module = Python.getInstance().getModule("android_smoke")
                val raw = module.callAttr("run_probe", filesDir.absolutePath).toString()
                val result = JSONObject(raw)
                val ok = result.optBoolean("ok", false)

                buildString {
                    append(if (ok) "PRUEBA SUPERADA" else "PRUEBA FALLIDA")
                    append("\n")
                    append("Python: ").append(result.optString("python"))
                    append("\n")
                    append("Contratos dominio: ").append(result.optString("domain_contracts"))
                    append("\n")
                    append("SQLAlchemy SQLite: ").append(result.optString("sqlalchemy_sqlite"))
                    append("\n")
                    append("SQLite PAPER (WAL/migración/reapertura): ").append(result.optString("paper_database"))
                    append("\n")
                    append("SQLite PAPER tras reinicio de proceso: ").append(
                        when (result.optString("paper_database_process_persistence")) {
                            "PASS" -> "PASS"
                            "PENDING_RESTART" -> "PENDIENTE · requiere cerrar y reabrir la app"
                            else -> result.optString("paper_database_process_persistence")
                        }
                    )
                    append("\\n")
                    append("Ed25519: ").append(result.optString("ed25519"))
                    append("\n")
                    append("Claves SQLite: ").append(result.optString("trusted_keys"))
                    append("\n")
                    append("Anti-repetición: ").append(result.optString("replay_protection"))
                    append("\n")
                    append("Persistencia tras reinicio: ").append(
                        when (result.optString("persistence")) {
                            "PASS" -> "PASS"
                            "PENDING_RESTART" -> "PENDIENTE · requiere reiniciar la app"
                            else -> result.optString("persistence")
                        }
                    )
                    append("\n\n")
                    append(result.optString("message"))
                }
            } catch (error: Exception) {
                "Error de compatibilidad\\n${error.javaClass.simpleName}: ${error.message}"
            }

            runOnUiThread {
                if (!isFinishing && !isDestroyed) {
                    statusText.text = output
                    testButton.isEnabled = true
                }
            }
        }
    }

    override fun onDestroy() {
        probeExecutor.shutdownNow()
        super.onDestroy()
    }
}
